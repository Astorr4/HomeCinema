"""Read named chapters from an active TorrServer Matroska file."""

import json
import math
import re
import subprocess
from functools import lru_cache
from pathlib import PurePosixPath
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, urlopen


PATH = "/homecinema-chapters"
TORRSERVER = "http://127.0.0.1:8090"
PROBES = BoundedSemaphore(2)
TITLES = {
    "recap", "previously", "previously on", "previous episode",
    "intro", "opening", "opening theme", "op",
    "outro", "ending", "ending theme", "ed",
    "credits", "end credits", "closing credits",
    "краткий пересказ", "пересказ", "в предыдущей серии", "ранее",
    "заставка", "вступление", "аутро", "эндинг", "титры", "финальные титры",
}


def parse_file(query):
    params = parse_qs(query, keep_blank_values=True, max_num_fields=2)
    if set(params) != {"hash", "index"} or any(len(values) != 1 for values in params.values()):
        raise ValueError("Invalid torrent file")
    file_hash, index = params["hash"][0], params["index"][0]
    if not re.fullmatch(r"[a-fA-F0-9]{40}", file_hash) or not re.fullmatch(r"[0-9]{1,6}", index):
        raise ValueError("Invalid torrent file")
    return file_hash.lower(), int(index)


def named_segments(probe):
    try:
        duration = float(probe.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        return []
    if not math.isfinite(duration) or duration <= 0:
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
        return []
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
    return named_segments(json.loads(result.stdout))[:128]
