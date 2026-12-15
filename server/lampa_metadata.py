from base64 import b32decode
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import build_opener, ProxyHandler, Request

from lampa_catalog import (
    ANIME_EPISODE, Catalog, audio_score, audio_state, clean, fold, language, release_numbers,
    release_quality, title_hints,
)
from lampa_tmdb import PATH as TMDB_PATH, Tmdb

from homecinema_config import JACKETT, ORIGIN, require_origin

JACRED = os.environ.get("JACRED_URL", "https://jacred.su").rstrip("/")
PROBE = os.environ.get("HOMECINEMA_PROBE_URL", "").rstrip("/")
TORRSERVER = "http://127.0.0.1:8090"
SEARCH_PATH = re.compile(r"/parser/api/v2\.0/indexers/(all|status:healthy)/results")
VIDEO_SUFFIXES = {
    ".mkv", ".mp4", ".m4v", ".webm", ".mov", ".avi", ".ts", ".m2ts", ".mts",
    ".wmv", ".asf", ".flv", ".mpg", ".mpeg", ".vob", ".mxf", ".rm", ".rmvb", ".ogv", ".3gp", ".3g2",
}
RUSSIAN = {"ru", "rus", "russian"}
TITLE_HINT = re.compile(r"\b(?:rus|russian|mvo|dvo|hdrezka|lostfilm|rudub)\b|дубляж|озвучка|многоголос|двуголос|пм[, ]|лм[, ]", re.I)
VALID_HASH = re.compile(r"[0-9a-f]{40}", re.I)
ANALYSIS_LOCK = threading.Lock()
CACHE_LIFETIME = 7 * 86400
RETRY_DELAY = 120
MAX_ATTEMPTS = 4
WORKERS = 2
PROBE_TIME = 13
EPISODE_PROBE_TIME = 21
SCAN_TTL = 30 * 60
MAX_SCANS = 32
SCAN_TOKEN = re.compile(r"[A-Za-z0-9_-]{22}")


def json_request(url, timeout, data=None, headers=None):
    headers = dict(headers or {})
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode()
    opener = build_opener(ProxyHandler({}))
    with opener.open(Request(url, data=body, headers=headers), timeout=timeout) as response:
        raw = response.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("JSON response too large")
    return json.loads(raw) if raw else None


def release_key(item):
    info_hash = str(item.get("InfoHash") or "")
    if VALID_HASH.fullmatch(info_hash):
        return info_hash.lower()
    for name in ("MagnetUri", "Link"):
        url = item.get(name)
        if isinstance(url, str):
            match = re.search(r"[?&]xt=urn:btih:([0-9a-f]{40}|[a-z2-7]{32})(?:&|$)", url, flags=re.I)
            if match:
                return match[1].lower() if len(match[1]) == 40 else b32decode(match[1].upper()).hex()
    parts = [str(item.get(key) or "") for key in ("Link", "Tracker", "Guid", "Title", "Size")]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def release_link(item):
    for name in ("MagnetUri", "Link"):
        url = item.get(name)
        if isinstance(url, str) and url.startswith("magnet:?xt=urn:btih:") and len(url) <= 8192:
            return url
    url = item.get("Link")
    if isinstance(url, str):
        link = urlsplit(url)
        if f"{link.scheme}://{link.netloc}" == ORIGIN and re.fullmatch(r"/parser/catalog/torrent/[0-9a-f]{48}", link.path):
            return "http://127.0.0.1:19091" + link.path
        if link.path.startswith("/dl/") and link.query:
            return JACKETT + link.path + "?" + link.query
    return None


def video_path(path):
    parts = re.split(r"[/\\]", path)
    return Path(parts[-1]).suffix.lower() in VIDEO_SUFFIXES and not any(re.search(
        r"\b(?:sample|trailer|тизер|трейлер|семпл)\b", fold(part)
    ) for part in parts)


def video_files(torrent):
    return [
        file for file in torrent.get("file_stats") or []
        if type(file.get("id")) is int and file["id"] >= 0
        and type(file.get("length")) is int and file["length"] > 0
        and video_path(file.get("path", ""))
    ]


def episode_files(videos, scope, release, *, title_fallback=True):
    season, episode = scope
    title_seasons, title_episodes = release_numbers(release["Title"])
    anime_first_season = release.get("homecinema_anime") and season == 1

    def matches(file):
        parts = re.split(r"[/\\]", file["path"])
        stem = Path(parts[-1]).stem
        explicit = re.findall(r"(?<![a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,4})((?:e\d{1,4})*)", stem, re.I)
        if len(explicit) > 1 or any(extra for _, _, extra in explicit):
            return any(int(s) == season and episode in [int(first), *map(int, re.findall(r"\d+", extra))]
                       for s, first, extra in explicit)
        seasons, episodes = release_numbers(stem)
        if not seasons:
            for directory in reversed(parts[:-1]):
                seasons, _ = release_numbers(directory)
                if seasons:
                    break
        if not seasons and title_fallback:
            seasons = title_seasons
        if not episodes and title_fallback:
            number = re.match(r"^(?:e(?:p)?\s*)?(\d{1,3})(?:\s*[-. _]|$)", stem, re.I)
            if not number and seasons:
                number = re.search(r"\s[-–]\s(\d{1,3})(?=\s*[\[(]|$)", stem)
            if number:
                episodes = [int(number[1])]
        if anime_first_season and not episodes and (match := ANIME_EPISODE.search(stem)):
            first = int(match[1])
            episodes = range(first, min(int(match[2] or first), first + 500) + 1)
        if anime_first_season and not seasons and episodes:
            seasons = [1]
        if seasons != [season]:
            return False
        if episodes:
            return episode in episodes
        return title_fallback and len(videos) == 1 and title_seasons == [season] and title_episodes == [episode]

    return sorted((file for file in videos if matches(file)), key=lambda file: file["path"].casefold())


def best_file(torrent, scope=None, release=None):
    videos = video_files(torrent)
    if scope:
        videos = episode_files(videos, scope, release)
    elif scope == () and len(videos) > 1:
        names = {f" {fold(name)} " for name in release["homecinema_movie_names"] if len(fold(name)) >= 2}
        videos = [file for file in videos if any(name in f" {fold(Path(file['path']).stem)} " for name in names)]
    return max(videos, key=lambda file: file["length"], default=None)


def extract_metadata(probe, suffix=""):
    if not isinstance(probe, dict) or not probe.get("streams"):
        raise ValueError("No media streams found")
    releases = []
    russian = False
    for stream in probe["streams"]:
        kind = stream.get("codec_type")
        if kind not in {"video", "audio", "subtitle"}:
            continue
        raw_tags = stream.get("tags")
        tags = {key.lower(): value for key, value in raw_tags.items()} if isinstance(raw_tags, dict) else {}
        language = str(tags.get("language") or "").strip().lower()
        code = re.split(r"[-_]", language, maxsplit=1)[0]
        if kind == "audio" and code in RUSSIAN:
            russian = True
        item = {"codec_type": kind}
        for name in ("width", "height", "channels"):
            if isinstance(stream.get(name), int):
                item[name] = stream[name]
        for name in ("codec_name", "color_transfer"):
            if re.fullmatch(r"[a-z0-9_-]{1,24}", str(stream.get(name, ""))):
                item[name] = stream[name]
        if kind == "audio":
            layout = stream.get("channel_layout")
            if isinstance(layout, str) and re.fullmatch(r"[a-zA-Z0-9 .()+_-]{1,32}", layout):
                item["channel_layout"] = layout
            profile = stream.get("profile")
            if isinstance(profile, str) and re.fullmatch(r"[a-zA-Z0-9 .()+_-]{1,48}", profile):
                item["profile"] = profile
        if kind == "video":
            profile = stream.get("profile")
            if isinstance(profile, str) and re.fullmatch(r"[a-zA-Z0-9 .()+_-]{1,48}", profile):
                item["profile"] = profile
            pixel_format = stream.get("pix_fmt")
            if isinstance(pixel_format, str) and re.fullmatch(r"[a-z0-9_]{1,24}", pixel_format):
                item["pix_fmt"] = pixel_format
            for name in ("avg_frame_rate", "r_frame_rate"):
                rate = stream.get(name)
                if isinstance(rate, str) and re.fullmatch(r"[0-9]{1,9}/[1-9][0-9]{0,8}", rate):
                    item[name] = rate
            level = stream.get("level")
            if type(level) is int and 0 <= level <= 255:
                item["level"] = level
            depth = str(stream.get("bits_per_raw_sample") or "")
            if re.fullmatch(r"[0-9]{1,2}", depth) and 1 <= int(depth) <= 16:
                item["bits_per_raw_sample"] = int(depth)
            bitrate = str(stream.get("bit_rate") or tags.get("bps") or tags.get("bps-eng") or "")
            if re.fullmatch(r"[0-9]{1,10}", bitrate) and 0 < int(bitrate) <= 1000000000:
                item["bit_rate"] = int(bitrate)
            disposition = stream.get("disposition")
            if isinstance(disposition, dict) and disposition.get("attached_pic") == 1:
                item["attached_pic"] = True
            sides = stream.get("side_data_list")
            if isinstance(sides, list) and any(
                isinstance(side, dict) and side.get("side_data_type") == "DOVI configuration record"
                for side in sides
            ):
                item["dolby_vision"] = True
        clean_tags = {}
        if code:
            clean_tags["language"] = "rus" if code in RUSSIAN else re.sub(r"[^a-z]", "", code)[:12]
        title = tags.get("title") or tags.get("handler_name")
        if isinstance(title, str):
            clean_tags["title"] = re.sub(r"[<>&\x00-\x1f]", "", title)[:100]
        if clean_tags:
            item["tags"] = clean_tags
        releases.append(item)
    format_info = probe.get("format") or {}
    bitrate = str(format_info.get("bit_rate") or "")
    container = suffix.lstrip(".") if suffix in VIDEO_SUFFIXES else ""
    if not container:
        raw_format = format_info.get("format_name")
        if isinstance(raw_format, str):
            container = raw_format.split(",", 1)[0]
            if not re.fullmatch(r"[a-z0-9_]{1,24}", container) or raw_format == "matroska,webm":
                container = ""
    if container == "mkv":
        container = "matroska"
    return {
        "languages": ["ru"] if russian else [],
        "media_format": container,
        "ffprobe": releases,
        "media_bitrate": int(bitrate) if bitrate.isascii() and bitrate.isdecimal() and len(bitrate) < 12 else 0,
    }


def inspect_release(link, scope=None, release=None):
    deadline = time.monotonic() + (EPISODE_PROBE_TIME if scope is not None else PROBE_TIME)
    torrent_hash = None

    def request(path, data=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Media analysis deadline")
        return json_request((PROBE or TORRSERVER) + path, remaining, data)

    try:
        torrent = request("/torrents", {"action": "add", "link": link, "save_to_db": False})
        torrent_hash = torrent["hash"]
        if not VALID_HASH.fullmatch(torrent_hash):
            torrent_hash = None
            raise ValueError("Invalid info hash")
        file = best_file(torrent, scope, release)
        while not file and not torrent.get("file_stats"):
            time.sleep(0.35)
            torrent = request("/torrents", {"action": "get", "hash": torrent_hash})
            file = best_file(torrent, scope, release)
        if file:
            probe = request(f"/ffp/{torrent_hash}/{file['id']}")
            metadata = extract_metadata(probe, Path(file["path"]).suffix.lower())
            if scope is not None:
                for track in metadata["ffprobe"]:
                    tags = track.get("tags", {})
                    if track["codec_type"] == "audio" and tags.get("language"):
                        tags["language_iso"] = language(tags["language"])
                metadata.update(InfoHash=torrent_hash.lower(), homecinema_file_id=file["id"],
                                homecinema_quality=release_quality([{"Title": "", **metadata}]))
            return metadata
        return {"languages": []}
    finally:
        if torrent_hash and PROBE and PROBE != TORRSERVER:
            try:
                json_request(PROBE + "/torrents", 2, {"action": "rem", "hash": torrent_hash})
            except (OSError, ValueError):
                pass


class MetadataCache:
    def __init__(self, path):
        self.path = path
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS metadata (id TEXT PRIMARY KEY, expires INTEGER, value TEXT)")

    def get(self, release):
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT value FROM metadata WHERE id = ? AND expires > ?",
                (release, int(time.time())),
            ).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, release, data, lifetime):
        now = int(time.time())
        with sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO metadata VALUES (?, ?, ?)", (release, now + lifetime, json.dumps(data)))
            db.execute("DELETE FROM metadata WHERE expires <= ?", (now,))


def episode_cache_key(key, scope):
    if scope == ():
        return f"movie:{key}"
    return f"episode:{scope[0]}:{scope[1]}:{key}" if scope else key


def cached_probe(cache, key, scope):
    metadata = cache.get(episode_cache_key(key, scope))
    # Older scans cached a missing file for a week, including unrecognized names.
    return None if scope and metadata == {"languages": []} else metadata


def probe_cached(key, link, cache, scope=None, release=None, catalog=None):
    metadata = cached_probe(cache, key, scope)
    key = episode_cache_key(key, scope)
    if metadata is None:
        try:
            magnet = catalog.torrent_magnet(link) if scope is not None and catalog else None
            metadata = inspect_release(magnet or link, scope, release)
            if magnet and metadata.get("homecinema_file_id") is not None:
                metadata.update(MagnetUri=magnet, Link=magnet)
            if scope is not None and metadata.get("homecinema_file_id") is None:
                metadata = {}
            cache.save(key, metadata, CACHE_LIFETIME if metadata else RETRY_DELAY)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            metadata = {}
            cache.save(key, metadata, RETRY_DELAY)
    return metadata


def probe_priority(candidate):
    item, _ = candidate[1]
    seeds = item.get("Seeders")
    return (bool(TITLE_HINT.search(str(item.get("Title") or ""))), seeds if isinstance(seeds, int) else 0)


def add_verified_metadata(results, cache):
    pending = {}
    for item in results:
        key = release_key(item)
        if cache.get(key) is None:
            link = release_link(item)
            if link:
                pending.setdefault(key, (item, link))
    if pending and ANALYSIS_LOCK.acquire(blocking=False):
        try:
            candidates = sorted(pending.items(), key=probe_priority, reverse=True)[:MAX_ATTEMPTS]
            with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                list(pool.map(lambda row: probe_cached(row[0], row[1][1], cache), candidates))
        finally:
            ANALYSIS_LOCK.release()
    selected = {}
    for item in results:
        key = release_key(item)
        metadata = cache.get(key)
        if metadata and "ru" in metadata.get("languages", []):
            selected.setdefault(key, {**item, **metadata})
    return list(selected.values())


def russian_audio(metadata):
    return [
        stream for stream in metadata.get("ffprobe", [])
        if stream.get("codec_type") == "audio" and stream.get("tags", {}).get("language") == "rus"
    ]


def needs_voice_probe(item):
    tracks = [stream for stream in item.get("ffprobe", []) if stream.get("codec_type") == "audio"]
    return (not tracks or any(not language(stream.get("tags", {}).get("language")) for stream in tracks)
            or any(not stream.get("tags", {}).get("title", "").strip() for stream in russian_audio(item)))


def fill_track_metadata(item, metadata):
    if not metadata or "ru" not in metadata.get("languages", []):
        return None
    existing = russian_audio(item)
    found = russian_audio(metadata)
    # The probe inspects one representative video. Retain the indexer's
    # tracks if probing a pack found fewer tracks or fewer named tracks.
    def named(tracks):
        return sum(bool(s.get("tags", {}).get("title", "").strip()) for s in tracks)

    if len(found) < len(existing) or named(found) < named(existing):
        return None
    return {**item, **metadata, "homecinema_id": release_key(item)}


class AudioScan:
    def __init__(self, token, initial, pending, cache, original=None, scope=None, catalog=None):
        self.token = token
        self.original = original
        self.expires = time.monotonic() + SCAN_TTL
        self.cache = cache
        self.scope = scope
        self.catalog = catalog
        self.updates = []
        self.pending = {}
        self.unavailable = 0
        self.initial = {release_key(item): item for item in initial}
        seen = set()
        for item in pending:
            if not isinstance(item, dict):
                continue
            key = release_key(item)
            if key in seen:
                continue
            seen.add(key)
            item = self.initial.get(key, item)
            link = release_link(item)
            if not link:
                self.unavailable += 1
                continue
            metadata = cached_probe(cache, key, scope)
            if metadata is None:
                self.pending[key] = (item, link)
            else:
                update = self.checked(item, metadata)
                if update:
                    self.initial[key] = update
        if self.original is not None:
            self.initial = {key: audio_state(item, self.original, key in self.pending)
                            for key, item in self.initial.items()}
        self.pending = dict(sorted(self.pending.items(), key=probe_priority, reverse=True))
        self.latest = self.snapshot()

    def checked(self, item, metadata):
        if not metadata.get("ffprobe"):
            self.unavailable += 1
        if self.scope is not None:
            if metadata.get("homecinema_file_id") is None:
                return None
            return {**item, **metadata, "homecinema_id": release_key(item),
                    "homecinema_quality": release_quality([{"Title": "", **metadata}])}
        if self.original is None:
            return fill_track_metadata(item, metadata)
        checked = {**item, **metadata} if metadata.get("ffprobe") and audio_score(metadata) >= audio_score(item) else item
        return {**audio_state(checked, self.original), "homecinema_id": release_key(item)}

    def snapshot(self):
        return {
            "Results": list(self.updates),
            "homecinema_scan": {
                "token": self.token if self.pending else "",
                "remaining": len(self.pending),
                "unavailable": self.unavailable,
            },
        }

    def step(self):
        if not ANALYSIS_LOCK.acquire(blocking=False):
            return self.latest
        try:
            batch = list(self.pending.items())[:WORKERS]
            if self.scope is not None and any(not VALID_HASH.fullmatch(key) for key, _ in batch):
                # Different links can resolve to the same TorrServer entry.
                batch = batch[:1]
            if batch:
                def probe(row):
                    key, (item, link) = row
                    return probe_cached(key, link, self.cache, self.scope, item, self.catalog)

                with ThreadPoolExecutor(max_workers=WORKERS) as pool:
                    metadata = list(pool.map(probe, batch))
                for (key, (item, _)), info in zip(batch, metadata):
                    update = self.checked(item, info)
                    if update:
                        self.updates.append(update)
                    del self.pending[key]
                self.latest = self.snapshot()
            return self.latest
        finally:
            ANALYSIS_LOCK.release()


class ProgressiveScan:
    def __init__(self, token, search, cache, original, scope=None):
        self.token = token
        self.search = search
        self.cache = cache
        self.original = original
        self.scope = scope
        self.expires = time.monotonic() + SCAN_TTL
        self.lock = threading.Lock()
        self.revision = 0
        self.items = []
        self.sources = {}
        self.audio = None

    def step(self, revision=-1, wait_for=0):
        with self.lock:
            pending = 0
            if self.audio is None:
                rows, self.sources, pending = self.search.snapshot(timeout=wait_for)
                if pending:
                    items = [
                        {**audio_state(row, self.original, needs_voice_probe(row)),
                         "homecinema_id": release_key(row)}
                        for row in rows
                    ]
                else:
                    self.audio = AudioScan(
                        self.token, rows, [row for row in rows if self.scope is not None or needs_voice_probe(row)],
                        self.cache, self.original, self.scope, self.search.catalog
                    )
                    items = [{**item, "homecinema_id": key} for key, item in self.audio.initial.items()]
                    self.audio.initial.clear()
                    self.search = None
                if items != self.items:
                    self.revision += 1
                    self.items = items

            if self.audio is not None and revision == self.revision:
                response = self.audio.step()
                return {**response, "homecinema_scan": {
                    **response["homecinema_scan"], "revision": self.revision
                }}

            state = self.audio.latest["homecinema_scan"] if self.audio is not None else {
                "token": self.token, "remaining": 0, "unavailable": 0
            }
            replace = revision != self.revision
            return {
                "Results": self.items if replace else [],
                "homecinema_replace": replace,
                "homecinema_sources": self.sources,
                "homecinema_original": self.original,
                "homecinema_scan": {**state, "search_remaining": pending, "revision": self.revision},
            }


class AudioScans:
    def __init__(self, cache):
        self.cache = cache
        self.scans = {}
        self.lock = threading.Lock()

    def begin(self, initial, pending, original=None):
        token = secrets.token_urlsafe(16)
        scan = AudioScan(token, initial, pending, self.cache, original)
        initial_results = [{**item, "homecinema_id": key} for key, item in scan.initial.items()]
        scan.initial.clear()
        if scan.pending:
            self.remember(scan)
        return {
            "Results": initial_results,
            "homecinema_scan": scan.latest["homecinema_scan"],
        }

    def begin_search(self, search, original, scope=None):
        scan = ProgressiveScan(secrets.token_urlsafe(16), search, self.cache, original, scope)
        result = scan.step(wait_for=0.65)
        if result["homecinema_scan"]["token"]:
            self.remember(scan)
        return result

    def remember(self, scan):
        with self.lock:
            now = time.monotonic()
            self.scans = {key: value for key, value in self.scans.items() if value.expires > now}
            if len(self.scans) >= MAX_SCANS:
                del self.scans[next(iter(self.scans))]
            self.scans[scan.token] = scan

    def get(self, token):
        if not SCAN_TOKEN.fullmatch(token):
            return None
        with self.lock:
            scan = self.scans.get(token)
            if scan and scan.expires > time.monotonic():
                scan.expires = time.monotonic() + SCAN_TTL
                return scan
        return None


def jacred_releases(query, args):
    params = {"apikey": "", "Query": query}
    for key in ("title", "title_original", "year", "is_serial"):
        if args.get(key):
            value = args[key][0].strip()
            if 0 < len(value) <= 240:
                params[key] = value
    try:
        data = json_request(
            f"{JACRED}/api/v2.0/indexers/all/results?{urlencode(params)}",
            8,
        )
        results = data["Results"] or []
    except (OSError, ValueError, KeyError, TypeError):
        return [], []
    verified = {}
    pending = []
    for item in results:
        if not isinstance(item, dict):
            continue
        magnet = item.get("MagnetUri")
        title = item.get("Title")
        tracker = item.get("Tracker")
        if not isinstance(magnet, str) or len(magnet) > 8192:
            continue
        if not re.match(r"^magnet:\?xt=urn:btih:(?:[0-9a-f]{40}|[a-z2-7]{32})(?:&|$)", magnet, flags=re.I):
            continue
        if not isinstance(title, str) or not isinstance(tracker, str):
            continue
        release = {
            "Title": re.sub(r"[<>&\x00-\x1f]", "", title)[:600],
            "Tracker": re.sub(r"[<>&\x00-\x1f]", "", tracker)[:120],
            "MagnetUri": magnet,
            "Link": magnet,
        }
        for key in ("Size", "Peers", "Seeders"):
            value = item.get(key)
            release[key] = value if isinstance(value, int) and not isinstance(value, bool) else 0
        date = item.get("PublishDate")
        if isinstance(date, str):
            release["PublishDate"] = re.sub(r"[^a-zA-Z0-9/ :+.-]", "", date)[:60]
        raw_probe = item.get("ffprobe")
        if isinstance(raw_probe, list) and raw_probe:
            try:
                metadata = extract_metadata({"streams": raw_probe})
            except (TypeError, ValueError, AttributeError):
                pending.append(release)
                continue
            tracks = russian_audio(metadata)
            if tracks:
                result = {**release, **metadata}
                key = release_key(release)
                verified.setdefault(key, result)
                if any(not stream.get("tags", {}).get("title", "").strip() for stream in tracks):
                    pending.append(result)
            elif not all(
                stream.get("tags", {}).get("language")
                for stream in metadata["ffprobe"] if stream["codec_type"] == "audio"
            ) or not any(stream["codec_type"] == "audio" for stream in metadata["ffprobe"]):
                pending.append(release)
        else:
            pending.append(release)
    return list(verified.values()), pending


class SearchHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        target = urlsplit(self.path)
        if tmdb := TMDB_PATH.fullmatch(target.path):
            try:
                status, body = self.server.tmdb.get(tmdb["endpoint"], target.query)
                self.reply(body, status)
            except (OSError, ValueError, http.client.HTTPException):
                self.reply({}, 502)
            return
        match = SEARCH_PATH.fullmatch(target.path)
        anime_search = target.path == "/parser/catalog/anilist"
        torrent_ticket = re.fullmatch(r"/parser/catalog/torrent/([0-9a-f]{48})", target.path)
        if torrent_ticket:
            try:
                token = torrent_ticket[1]
                payload = self.server.catalog.torrent(token)
                if payload is None:
                    self.send_error(404)
                elif target.query == "hc_open=1":
                    if isinstance(payload, str):
                        self.reply({"magnet": payload})
                    else:
                        self.server.catalog.remember_torrent(token, payload)
                        self.reply({"download": True})
                elif isinstance(payload, str):
                    self.send_response(302)
                    self.send_header("Location", payload)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-bittorrent")
                    self.send_header("Content-Disposition", 'attachment; filename="release.torrent"')
                    self.send_header("Content-Length", str(len(payload)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (OSError, ValueError):
                self.send_error(502, "Torrent unavailable")
            return
        if not match and not anime_search:
            self.send_error(404)
            return
        try:
            args = parse_qs(target.query, max_num_fields=40)
        except ValueError:
            self.send_error(400)
            return
        if anime_search:
            query = clean(args.get("query", [""])[0], 160)
            if not query:
                self.reply({"results": []})
                return
            if not self.server.catalog.active.acquire(blocking=False):
                self.send_error(503, "Catalog busy")
                return
            try:
                self.reply({"results": self.server.catalog.anime(query)})
            except (OSError, KeyError, TypeError, ValueError):
                self.send_error(502, "AniList unavailable")
            finally:
                self.server.catalog.active.release()
            return
        if "hc_scan" in args:
            scan = self.server.scans.get(args["hc_scan"][0])
            if scan is None:
                self.send_error(404)
            else:
                try:
                    if isinstance(scan, ProgressiveScan):
                        raw_revision = args.get("hc_revision", [""])[0]
                        revision = int(raw_revision) if re.fullmatch(r"[0-9]{1,8}", raw_revision) else -1
                        self.reply(scan.step(revision))
                    else:
                        self.reply(scan.step())
                except sqlite3.Error:
                    self.send_error(503, "Metadata cache unavailable")
            return
        scan_voices = args.get("hc_voices") == ["1"]
        query = next((values[0].strip() for key, values in args.items() if key.lower() == "query"), "")
        if not query or len(query) > 240:
            self.reply({"Results": []})
            return
        if args.get("hc_unified") == ["1"]:
            try:
                original = language(args.get("hc_original", [""])[0])
                if args.get("hc_progress") == ["1"] and args.get("hc_count") != ["1"]:
                    numbers = [args.get(name, [""])[0] for name in ("hc_season", "hc_episode")]
                    scope = tuple(map(int, numbers)) if all(re.fullmatch(r"[0-9]{1,4}", n) for n in numbers) else None
                    if scope is None and args.get("hc_media") == ["movie"] and args.get("is_serial") == ["1"]:
                        scope = ()
                    search = self.server.catalog.start_releases(query, args)
                    self.reply(self.server.scans.begin_search(search, original, scope))
                    return
                releases, sources = self.server.catalog.releases(query, args)
                if args.get("hc_listing") == ["1"]:
                    numbers = [args.get(name, [""])[0] for name in ("hc_season", "hc_episode")]
                    scope = tuple(map(int, numbers)) if all(re.fullmatch(r"[0-9]{1,4}", n) for n in numbers) else None
                    if scope is None and args.get("hc_media") == ["movie"]:
                        scope = ()
                    enriched = []
                    for row in releases:
                        metadata = cached_probe(self.server.cache, release_key(row), scope)
                        enriched.append({**row, **metadata} if metadata and metadata.get("ffprobe") else row)
                    self.reply({"Results": enriched, "homecinema_sources": sources})
                    return
                if args.get("hc_count") == ["1"]:
                    summary = {"count": len(releases), "sources": sources,
                               "hints": title_hints(releases) if args.get("hc_hints") == ["1"] else []}
                    if args.get("hc_quality") == ["1"]:
                        summary["quality"] = release_quality(releases)
                    self.reply(summary)
                    return
                pending = [row for row in releases if needs_voice_probe(row)]
                data = self.server.scans.begin(releases, pending, original)
                self.reply({**data, "homecinema_sources": sources, "homecinema_original": original})
            except (TimeoutError, sqlite3.Error):
                self.send_error(503, "Search unavailable")
            return
        verified, pending = jacred_releases(query, args)
        if verified:
            if scan_voices:
                try:
                    self.reply(self.server.scans.begin(verified, pending))
                except sqlite3.Error:
                    self.send_error(503, "Metadata cache unavailable")
            else:
                self.reply({"Results": verified})
            return
        if not self.server.api_key:
            self.reply({"Results": pending})
            return
        upstream_args = urlencode({"apikey": self.server.api_key, "Query": query})
        try:
            data = json_request(
                f"{JACKETT}/api/v2.0/indexers/{match[1]}/results?{upstream_args}",
                9,
            )
            releases = pending + data["Results"]
            if scan_voices:
                data = self.server.scans.begin([], releases)
            else:
                data["Results"] = add_verified_metadata(releases, self.server.cache)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
            self.log_error("Search failed: %s", type(error).__name__)
            self.send_error(502, "Parser unavailable")
            return
        self.reply(data)

    def reply(self, body, status=200):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_request(self, *args):
        pass


def main():
    require_origin()
    cache = MetadataCache(Path(os.environ["STATE_DIRECTORY"]) / "tracks.sqlite3")
    credentials = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/run/credentials"))
    jackett_credential = credentials / "jackett-api-key"
    key = jackett_credential.read_text().strip() if jackett_credential.is_file() else ""
    prowlarr_credential = credentials / "prowlarr-api-key"
    prowlarr_key = prowlarr_credential.read_text().strip() if prowlarr_credential.is_file() else ""
    prowlarr = os.environ.get("PROWLARR_URL", "http://127.0.0.1:9696")
    with ThreadingHTTPServer(("127.0.0.1", 19091), SearchHandler) as server:
        server.cache = cache
        server.scans = AudioScans(cache)
        server.api_key = key
        server.catalog = Catalog(json_request, JACRED, JACKETT, key, extract_metadata, release_key,
                                 prowlarr, prowlarr_key)
        server.tmdb = Tmdb(server.catalog.cached)
        server.serve_forever()


if __name__ == "__main__":
    main()
