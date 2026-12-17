"""Read named chapters from an active TorrServer Matroska file."""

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
TITLES = {
    "recap", "previously", "previously on", "previous episode",
    "intro", "opening", "opening theme", "opening credits", "op",
    "outro", "ending", "ending theme", "ed",
    "credits", "end credits", "closing credits",
    "краткий пересказ", "пересказ", "в предыдущей серии", "ранее",
    "заставка", "вступление", "аутро", "эндинг", "титры", "финальные титры",
}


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


def duration_seconds(probe):
    try:
        duration = float(probe.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        return 0
    return duration if math.isfinite(duration) and duration > 0 else 0


def named_segments(probe):
    duration = duration_seconds(probe)
    if not duration:
        return []
    segments = set()
    for chapter in probe.get("chapters", []):
        title = " ".join(str(chapter.get("tags", {}).get("title", "")).casefold().split())
        if title not in TITLES:
            continue
        try:
            start, end = float(chapter["start_time"]), float(chapter["end_time"])
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= start < end <= duration + 0.1 and start < duration:
            segments.add((start, min(duration, end)))
    return [{"start": start, "end": end} for start, end in sorted(segments)]


@lru_cache(maxsize=256)
def read_chapters(file_hash, index):
    request = Request(TORRSERVER + "/torrents",
                      data=json.dumps({"action": "get", "hash": file_hash}).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=3) as response:
        files = json.loads(response.read(4 * 1024 * 1024)).get("file_stats") or []
    file = next((row for row in files if row.get("id") == index and row.get("length", 0) > 0), None)
    if file is None:
        raise FileNotFoundError
    if PurePosixPath(file.get("path", "")).suffix.lower() not in {".mkv", ".webm"}:
        return [], 0
    stream = TORRSERVER + "/stream/video.mkv?" + urlencode({"link": file_hash, "index": index, "play": 1})
    result = subprocess.run(
        ["/usr/bin/ffprobe", "-v", "error", "-max_alloc", "16777216", "-rw_timeout", "12000000",
         "-protocol_whitelist", "http,tcp", "-analyzeduration", "1500000", "-probesize", "2000000",
         "-f", "matroska", "-show_chapters",
         "-show_entries", "format=duration:chapter=start_time,end_time:chapter_tags=title",
         "-of", "json", stream],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        timeout=16, check=True,
    )
    probe = json.loads(result.stdout)
    return named_segments(probe)[:128], duration_seconds(probe)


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


def introdb_segments(episode, duration):
    if not episode or not duration:
        return []
    try:
        data = fetch_introdb(episode, int(monotonic()) // 1800)
    except (OSError, ValueError):
        return []

    def interval(kind):
        row = data.get(kind)
        if data.get("no_" + kind) or not isinstance(row, dict):
            return None
        start, end = row.get("start_sec"), row.get("end_sec")
        if type(start) in (float, int) and type(end) in (float, int) and 0 <= start < end <= duration + 5:
            if start < duration:
                return start, min(end, duration)
        return None

    # IntroDB does not identify the release. Reject episodes whose ending
    # disagrees with the file length and keep external segments manual-only.
    outro = interval("outro")
    if not outro or abs(data["outro"]["end_sec"] - duration) > 5:
        return []
    segments = [(start, end) for start, end in sorted(filter(None, (interval("recap"), interval("intro"))))
                if end <= outro[0]]
    segments.append(outro)
    return [{"start": start, "end": end, "estimated": True} for start, end in segments]
