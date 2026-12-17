"""Look up IntroDB skip markers for an active TorrServer episode."""

import json
import math
import re
import subprocess
from functools import lru_cache
from pathlib import PurePosixPath
from threading import BoundedSemaphore
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, urlopen


PATH = "/homecinema-chapters"
TORRSERVER = "http://127.0.0.1:8090"
INTRODB = "https://api.introdb.app/segments"
PROBES = BoundedSemaphore(2)
SKIP_TYPES = ("recap", "intro", "outro")


def parse_file(query):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=5)
    required = {"hash", "index"}
    episode_keys = {"imdb_id", "season", "episode"}
    if set(params) not in (required, required | episode_keys) or any(len(values) != 1 for values in params.values()):
        raise ValueError("Invalid torrent file")
    file_hash, index = params["hash"][0], params["index"][0]
    if not re.fullmatch(r"[a-fA-F0-9]{40}", file_hash) or not re.fullmatch(r"[0-9]{1,6}", index):
        raise ValueError("Invalid torrent file")
    episode = None
    if episode_keys.issubset(params):
        imdb, season, number = (params[key][0] for key in ("imdb_id", "season", "episode"))
        if not re.fullmatch(r"tt[0-9]{7,10}", imdb) or not all(
            re.fullmatch(r"[1-9][0-9]{0,3}", value) for value in (season, number)
        ):
            raise ValueError("Invalid episode")
        episode = imdb, int(season), int(number)
    return file_hash.lower(), int(index), episode


@lru_cache(maxsize=256)
def read_duration(file_hash, index):
    request = Request(TORRSERVER + "/torrents",
                      data=json.dumps({"action": "get", "hash": file_hash}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=3) as response:
        files = json.loads(response.read(4 * 1024 * 1024)).get("file_stats") or []
    file = next((row for row in files if row.get("id") == index and row.get("length", 0) > 0), None)
    if file is None:
        raise FileNotFoundError
    if PurePosixPath(file.get("path", "")).suffix.lower() not in {".mkv", ".webm"}:
        return 0
    stream = TORRSERVER + "/stream/video.mkv?" + urlencode({"link": file_hash, "index": index, "play": 1})
    command = [
        "/usr/bin/ffprobe", "-v", "error", "-max_alloc", "16777216", "-rw_timeout", "12000000",
        "-protocol_whitelist", "http,tcp", "-analyzeduration", "1500000", "-probesize", "2000000",
        "-f", "matroska", "-show_entries", "format=duration", "-of", "json", stream,
    ]
    # A cold torrent can fail to return a usable Matroska header on the first read.
    for timeout in (7, 9):
        try:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=timeout, check=True)
            break
        except subprocess.SubprocessError:
            if timeout == 9:
                raise
    probe = json.loads(result.stdout)
    try:
        duration = float(probe.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        return 0
    return duration if math.isfinite(duration) and duration > 0 else 0


@lru_cache(maxsize=256)
def fetch_introdb(episode, _cache_window):
    imdb, season, number = episode
    query = urlencode({"imdb_id": imdb, "season": season, "episode": number})
    try:
        with urlopen(INTRODB + "?" + query, timeout=2) as response:
            raw = response.read(8193)
    except HTTPError as error:
        with error:
            if error.code == 404:
                return {}
        raise
    if len(raw) > 8192:
        raise ValueError("IntroDB response too large")
    data = json.loads(raw)
    if not isinstance(data, dict) or (data.get("imdb_id"), data.get("season"), data.get("episode")) != episode:
        raise ValueError("Unexpected IntroDB episode")
    return data


def introdb_segments(file_hash, index, episode):
    try:
        data = fetch_introdb(episode, int(monotonic()) // 1800)
    except (OSError, ValueError):
        return []

    intervals = set()
    for kind in SKIP_TYPES:
        row = data.get(kind)
        if data.get("no_" + kind) or not isinstance(row, dict):
            continue
        start, end = row.get("start_sec"), row.get("end_sec")
        if type(start) in (float, int) and type(end) in (float, int) and 0 <= start < end < math.inf:
            intervals.add((start, end))
    if not intervals:
        return []

    duration = read_duration(file_hash, index)
    # Validate each marker independently. IntroDB can have a valid intro
    # alongside an outro from a different cut of the episode.
    return [{"start": start, "end": min(end, duration), "estimated": True}
            for start, end in sorted(intervals) if start < duration and end <= duration + 5]
