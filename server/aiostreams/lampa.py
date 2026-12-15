"""Use the private AIOStreams profile from the authenticated Lampa site."""

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
from html import escape
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from lampa_catalog import Catalog, MAGNET, PICTURE_SIZE, clean, language, release_numbers
from lampa_metadata import (
    EPISODE_PROBE_TIME, SEARCH_PATH, TMDB_PATH, VALID_HASH, Tmdb, episode_files, extract_metadata,
    json_request, release_key, video_files, video_path,
)

from homecinema_config import ORIGIN, require_origin
AIO = "http://127.0.0.1:19093"
INDEXERS = "http://127.0.0.1:19091"
TORRSERVER = "http://127.0.0.1:8090"
MEDIA = ("/api/v1/debrid/playback/", "/api/v1/engine/stream/")
QUALITIES = {f"{p}p": f"{p}p" for p in (1440, 1080, 720, 576, 540, 480, 360, 240, 144)}
QUALITIES.update({"2160p": "4K", "4320p": "8K"})
TICKET = re.compile(
    r"/homecinema-aio/(play|tracks|media|native|compatible|episode|episode-media|subtitle)/"
    r"([0-9a-f]{48})(?:/([^/]+))?"
)
CLIENT = 'MediaBrowser Client="HomeCinema", Device="Web", DeviceId="homecinema-lampa", Version="1.0"'
INPUT_FORMATS = "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,avi,mpegts,mpeg,asf,flv,ogg,mxf,rm"
INPUT_PROTOCOLS = "https,tls,tcp,crypto"
MP4_VIDEO = {"h264": "avc1", "hevc": "hvc1", "av1": "av01", "vp9": "vp09"}
TEXT_SUBTITLE_CODECS = {"subrip", "ass", "ssa", "webvtt", "mov_text", "text"}
VTT_TIME = re.compile(r"(?:[0-9]{2,}:)?[0-9]{2}:[0-9]{2}\.[0-9]{3} --> (?:[0-9]{2,}:)?[0-9]{2}:[0-9]{2}\.[0-9]{3}")
VIDEO_HEIGHTS = (4320, 2160, 1440, 1080, 720, 576, 540, 480, 360, 240, 144)
VIDEO_WIDTHS = ((7680, 4320), (3840, 2160), (2560, 1440), (1920, 1080), (1280, 720))
TORRENT_LINK = re.compile(re.escape(ORIGIN) + r"(/parser/catalog/torrent/[0-9a-f]{48})")
SOURCE_TYPES = (
    (r"remux", "Remux"), (r"blu[ ._-]*ray|b[dr]rip", "BluRay"),
    (r"web[ ._-]*dl", "WEB-DL"), (r"web[ ._-]*rip", "WEBRip"), (r"hdtv", "HDTV"),
    (r"dvd[ ._-]*rip|dvd[579]?", "DVD"), (r"hdcam|camrip|cam", "CAM"),
    (r"hdscr|dvdscr|scr", "SCR"), (r"hdts|telesync|ts", "TS"), (r"hdtc|telecine|tc", "TC"),
)
AUDIO_FORMATS = (
    (r"true[ ._-]*hd", "Dolby TrueHD"), (r"e[ ._-]*ac[ ._-]*3|ddp|dd\+", "Dolby Digital Plus"),
    (r"ac[ ._-]*3", "Dolby Digital"), (r"dts[ ._-]*hd[ ._-]*ma", "DTS-HD MA"),
    (r"dts[ ._-]*hd", "DTS-HD"), (r"dts[ .:_-]*x", "DTS:X"),
    (r"dts", "DTS"), (r"flac", "FLAC"), (r"aac", "AAC"), (r"opus", "Opus"),
    (r"mp3", "MP3"), (r"lpcm|pcm", "PCM"), (r"atmos", "Dolby Atmos"),
)
LANGUAGE_TAG = re.compile(r"(?<![a-zа-я0-9])(rus|eng|jpn|ukr|spa|fra|ger|ita|kor|zho|рус|англ)(?![a-zа-я0-9])", re.I)
CHANNELS = re.compile(r"(?<![\d.])(?:[257]\.1|2\.0|1\.0)(?![\d.])")


class MediaUnavailable(Exception):
    """The source did not return usable media headers."""


@dataclass(frozen=True)
class EpisodeRequest:
    scope: tuple[int, int] | None
    title: str
    anime: bool
    link: str
    stream: str | None
    filename: str


def get(args, key):
    return args.get(key, [""])[0]


def content_ids(args):
    is_series = get(args, "hc_media") == "tv" or get(args, "is_serial") == "2"
    kind = "series" if is_series else "movie"
    season, episode = get(args, "hc_season") or "1", get(args, "hc_episode") or "1"
    if not re.fullmatch(r"[0-9]{1,4}", season) or not re.fullmatch(r"[0-9]{1,4}", episode):
        raise ValueError("Invalid episode")
    suffix = f":{int(season)}:{int(episode)}" if is_series else ""
    imdb, tmdb, anilist = (get(args, key) for key in ("hc_imdb", "hc_tmdb", "hc_anilist"))
    lookups = []
    if re.fullmatch(r"tt[0-9]{5,12}", imdb):
        lookups.append(("IMDb", kind, imdb + suffix))
    if re.fullmatch(r"[1-9][0-9]{0,9}", tmdb):
        lookups.append(("TMDB", kind, "tmdb:" + tmdb + suffix))
    if re.fullmatch(r"[1-9][0-9]{0,9}", anilist) and (not is_series or int(season) == 1):
        lookups.append(("AniList", "anime" if is_series else kind,
                        "anilist:" + anilist + (f":{int(episode)}" if is_series else "")))
    return lookups


def labels(value):
    return value if isinstance(value, list) else [value]


def named_tags(text, patterns):
    return [label for pattern, label in patterns if re.search(
        rf"(?<![a-z0-9])(?:{pattern})(?![a-z0-9])", text, re.I
    )]


def release_description(title, filename="", parsed=None, streams=()):
    parsed = parsed or {}
    name = f"{filename} {title}".strip()
    description = clean(parsed.get("quality"), 32)
    if not description or description.lower() == "unknown":
        description = next(iter(named_tags(name, SOURCE_TYPES)), "")
    else:
        description = next(iter(named_tags(description, SOURCE_TYPES)), description)
    tagged_size = PICTURE_SIZE.search(filename) or PICTURE_SIZE.search(title)
    parsed_size = clean(parsed.get("resolution"), 12).lower()
    resolution = QUALITIES.get(parsed_size)
    if not resolution and re.fullmatch(r"[1-9][0-9]{2,3}[pi]", parsed_size):
        resolution = parsed_size
    if not resolution and tagged_size:
        size = tagged_size[1]
        resolution = QUALITIES.get(size + "p") if size else "8K" if tagged_size[0].lower() == "8k" else "4K"
        if size and tagged_size[0][-1].lower() == "i":
            resolution = size + "i"
    language_tags = []
    for tag in [*labels(parsed.get("languages")), *labels(parsed.get("language")), *LANGUAGE_TAG.findall(name)]:
        if not isinstance(tag, str):
            continue
        code = {"original": "original", "рус": "ru", "англ": "en"}.get(tag.lower()) or language(tag)
        if code and code not in language_tags:
            language_tags.append(code)
    for stream in streams:
        if stream.get("codec_type") == "audio":
            code = language((stream.get("tags") or {}).get("language"))
            if code and code not in language_tags:
                language_tags.append(code)
    audio_text = " ".join(tag for key in ("audioTags", "audioCodec", "audioChannels")
                          for tag in labels(parsed.get(key)) if isinstance(tag, str))
    audio_name = re.sub(r"(?i)(ddp|dd\+|aac|ac3)(?=[257]\.1|2\.0|1\.0)", r"\1 ", name)
    formats = named_tags(f"{audio_text} {audio_name}", AUDIO_FORMATS)
    if any(label.startswith("DTS-") or label == "DTS:X" for label in formats):
        formats = [label for label in formats if label != "DTS"]
    if "DTS-HD MA" in formats and "DTS-HD" in formats:
        formats.remove("DTS-HD")
    channels = CHANNELS.findall(audio_text)
    if formats:
        channels += CHANNELS.findall(audio_name)
    return {
        "homecinema_quality": resolution or None,
        "homecinema_release_type": description,
        "homecinema_languages": language_tags,
        "homecinema_audio_tags": formats + list(dict.fromkeys(channels)),
    }


def indexed_link(value):
    if not isinstance(value, str) or len(value) > 8192 or re.search(r"[\x00-\x1f<>]", value):
        return ""
    if MAGNET.match(value):
        return value
    match = TORRENT_LINK.fullmatch(value)
    return match[1] if match else ""


def release_date(value):
    value = clean(value, 40)
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9:.]+(?:Z|[+-][0-9:]+)?)?", value):
        return value
    return "1970-01-01T00:00:00Z"


def media_url(value):
    if not isinstance(value, str) or not value.startswith(ORIGIN + "/"):
        return None
    parts = urlsplit(value)
    if not parts.path.startswith(MEDIA) or parts.fragment or any(ord(char) < 33 for char in value):
        return None
    return value


def verified_quality(streams):
    video = next((stream for stream in streams if stream["codec_type"] == "video"
                  and not stream.get("attached_pic") and stream.get("height") and stream.get("width")), None)
    if not video:
        return None
    width, height = video["width"], video["height"]
    wide = next((p for pixels, p in VIDEO_WIDTHS if width >= pixels), 0) if width >= height else 0
    tall = next((p for p in VIDEO_HEIGHTS if height >= p), 0)
    return QUALITIES.get(f"{max(wide, tall)}p")


def episode_stream(url):
    return url.startswith(TORRSERVER + "/stream/")


def input_protocols(url):
    return INPUT_PROTOCOLS + ",http" if episode_stream(url) else INPUT_PROTOCOLS


def video_output_args(video, mode):
    tag = MP4_VIDEO.get(video.get("codec_name"))
    if tag and mode != "compatible":
        return ["-c:v", "copy", "-tag:v", tag]
    scale = "scale=w='min(1280,iw)':h='min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"
    transfer = video.get("color_transfer")
    if transfer in {"smpte2084", "arib-std-b67"}:
        scale += (f",zscale=pin=2020:tin={transfer}:min=2020_ncl:t=linear:npl=100,"
                  "format=gbrpf32le,tonemap=mobius,zscale=p=709:t=709:m=709:r=tv")
    return ["-vf", scale + ",format=yuv420p", "-c:v", "libx264", "-threads:v", "2",
            "-preset", "ultrafast", "-crf", "22", "-fpsmax", "30",
            "-force_key_frames", "expr:gte(t,n_forced*2)", "-tag:v", "avc1"]


def plain_subtitles(raw):
    return "\n".join(
        line if VTT_TIME.fullmatch(line) else escape(line, quote=False)
        for line in raw.decode("utf-8", "replace").split("\n")
    ).encode()


class Bridge:
    def __init__(self, profile):
        self.profile = profile
        self.catalog = Catalog(json_request, "", "", "", None, None)
        self.tmdb = Tmdb(self.catalog.cached)
        self.tickets = OrderedDict()
        self.lock = threading.Lock()
        self.search_slots = threading.BoundedSemaphore(6)
        self.extra_slots = threading.BoundedSemaphore(3)
        self.probe_slots = threading.BoundedSemaphore(6)
        self.episode_slots = threading.BoundedSemaphore(3)
        self.play_slots = threading.BoundedSemaphore(4)
        self.encode_slot = threading.BoundedSemaphore(1)
        self.login_lock = threading.Lock()
        self.login = None

    def add_ticket(self, release):
        ticket = secrets.token_hex(24)
        with self.lock:
            self.tickets[ticket] = (time.monotonic() + 6 * 3600, release)
            if len(self.tickets) > 4000:
                self.tickets.popitem(last=False)
        return ticket

    def ticket(self, key):
        with self.lock:
            expires, release = self.tickets.get(key, (0, None))
            return release if expires > time.monotonic() else None

    def search(self, args, mode):
        if mode == "indexers":
            result = self.search_indexers(args)
            result["Results"] = self.attach_episodes(result["Results"], args)
            return result
        lookups = content_ids(args)
        lookups = lookups[1:] if mode == "alternate" else lookups[:1]
        slots = self.extra_slots if mode == "alternate" else self.search_slots
        if not self.profile or not lookups:
            return {"Results": [], "homecinema_sources": {}}
        if not slots.acquire(blocking=False):
            raise TimeoutError("Search busy")
        try:
            rows, states = [], {}
            for label, kind, identifier in lookups:
                try:
                    hits = self.catalog.cached(
                        ("aio", kind, identifier),
                        lambda: self.fetch_releases(kind, identifier, 14 if mode == "alternate" else 44),
                        120, empty_seconds=15,
                    )
                except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
                    states["AIOStreams · " + label] = False
                else:
                    states["AIOStreams · " + label] = True
                    rows.extend({**hit, "homecinema_search_sources": ["AIOStreams · " + label]} for hit in hits)
            return {"Results": self.attach_episodes(rows, args), "homecinema_sources": states}
        finally:
            slots.release()

    def attach_episodes(self, rows, args):
        if get(args, "hc_media") != "tv" and get(args, "is_serial") != "2":
            return [
                {**row, "homecinema_episode_lookup": self.add_ticket(
                    EpisodeRequest(None, row["Title"], False, row["homecinema_link"], None, "")
                )} if not row.get("homecinema_aio") and row.get("homecinema_link") else row
                for row in rows
            ]
        parts = (get(args, "hc_season") or "1", get(args, "hc_episode") or "1")
        if not all(re.fullmatch(r"[0-9]{1,4}", number) for number in parts) or int(parts[1]) < 1:
            raise ValueError("Invalid episode")
        scope = int(parts[0]), int(parts[1])
        anime = get(args, "hc_anime") == "1" or bool(get(args, "hc_anilist"))
        results = []
        for row in rows:
            lookup = EpisodeRequest(scope, row["Title"], anime, row.get("homecinema_link", ""),
                                    row.get("homecinema_aio"), row.get("homecinema_filename", ""))
            results.append({**row, "homecinema_episode_lookup": self.add_ticket(lookup)})
        return results

    def episode_options(self, lookup):
        release = {"Title": lookup.title, "homecinema_anime": lookup.anime}
        stream = self.ticket(lookup.stream)
        labeled = lookup.scope and lookup.filename and video_path(lookup.filename) and episode_files(
            [{"path": lookup.filename}], lookup.scope, release, title_fallback=False,
        )
        # A standalone episode already bound to its AIOStreams URL needs no P2P lookup.
        explicit_title = lookup.scope and release_numbers(lookup.title) == ([lookup.scope[0]], [lookup.scope[1]])
        if stream and labeled and (explicit_title or lookup.title == lookup.filename or not lookup.link):
            return [{"name": lookup.filename, "size": None, "ticket": lookup.stream}]
        if not lookup.link:
            raise MediaUnavailable
        if not self.episode_slots.acquire(blocking=False):
            raise TimeoutError("Episode lookups busy")
        try:
            torrent_hash, videos = self.torrent_files(lookup.link)
        finally:
            self.episode_slots.release()
        names = [clean(re.split(r"[/\\]", file["path"])[-1], 220) for file in videos]
        options = []
        matching = episode_files(videos, lookup.scope, release) if lookup.scope else sorted(
            videos, key=lambda file: (-file["length"], file["path"].casefold())
        )
        for file in matching:
            original_name = re.split(r"[/\\]", file["path"])[-1]
            name = clean(original_name, 220) or "Эпизод"
            if stream and labeled and name == lookup.filename and names.count(name) == 1:
                ticket = lookup.stream
            else:
                path = "/stream/episode" + Path(original_name).suffix.lower()
                query = urlencode({"link": torrent_hash, "index": file["id"], "play": ""})
                ticket = self.add_ticket((TORRSERVER + path + "?" + query, name, False))
            label = clean(file["path"].replace("\\", "/"), 500) or name
            options.append({"name": label, "size": file["length"], "ticket": ticket})
        return options

    def torrent_files(self, link):
        if link.startswith("/parser/catalog/torrent/"):
            result = json_request(INDEXERS + link + "?hc_open=1", 10)
            link = result.get("magnet") or (INDEXERS + link if result.get("download") is True else "")
        if not link:
            raise MediaUnavailable
        deadline = time.monotonic() + EPISODE_PROBE_TIME
        torrent = json_request(TORRSERVER + "/torrents", EPISODE_PROBE_TIME,
                               {"action": "add", "link": link, "save_to_db": False})
        torrent_hash = torrent.get("hash") if isinstance(torrent, dict) else None
        if not isinstance(torrent_hash, str) or not VALID_HASH.fullmatch(torrent_hash):
            raise MediaUnavailable
        while not torrent.get("file_stats"):
            remaining = deadline - time.monotonic()
            if remaining <= 0.35:
                raise MediaUnavailable
            time.sleep(0.35)
            torrent = json_request(TORRSERVER + "/torrents", remaining - 0.35,
                                   {"action": "get", "hash": torrent_hash})
            if not isinstance(torrent, dict):
                raise MediaUnavailable
        return torrent_hash.lower(), video_files(torrent)

    def search_indexers(self, args):
        query = clean(get(args, "Query") or get(args, "title") or get(args, "title_original"))
        if not query:
            return {"Results": [], "homecinema_sources": {}}
        allowed = ("title", "title_original", "year", "is_serial", "hc_media", "hc_imdb",
                   "hc_season", "hc_episode", "hc_alias", "hc_anime")
        lookup = {key: args[key][:7 if key == "hc_alias" else 1] for key in allowed if key in args}
        lookup.update(Query=query, hc_unified="1", hc_listing="1")
        result = json_request(
            INDEXERS + "/parser/api/v2.0/indexers/all/results?" + urlencode(lookup, doseq=True), 32,
        )
        found = []
        for row in result["Results"]:
            link = indexed_link(row.get("MagnetUri") or row.get("Link"))
            if not link:
                continue
            title = clean(row.get("Title"), 600)
            infohash = row.get("InfoHash") or (release_key(row) if link.startswith("magnet:") else "")
            streams = row.get("ffprobe") or []
            for track in streams:
                tags = track.get("tags") or {}
                if tags.get("language"):
                    tags["language_iso"] = language(tags["language"])
            found.append({
                "Title": title, "Tracker": clean(row.get("Tracker"), 200),
                "Size": row.get("Size") or 0, "Seeders": row.get("Seeders") or 0,
                "Peers": row.get("Peers") or 0, "PublishDate": row.get("PublishDate") or "1970-01-01T00:00:00Z",
                "InfoHash": infohash, "homecinema_link": link,
                "homecinema_id": release_key(row),
                "homecinema_search_sources": row.get("homecinema_search_sources") or [],
                "homecinema_indexed_tracks": streams, "media_bitrate": row.get("media_bitrate") or 0,
                **release_description(title, streams=streams),
            })
        return {"Results": found, "homecinema_sources": result["homecinema_sources"]}

    def fetch_releases(self, kind, identifier, timeout):
        uuid, secret = self.profile["uuid"], self.profile["encryptedPassword"]
        path = f"/stremio/{uuid}/{secret}/stream/{kind}/{quote(identifier, safe=':')}.json"
        try:
            result = json_request(AIO + path, timeout, headers={"User-Agent": "AIOStreams/HomeCinema"})
        except HTTPError as error:
            if error.code == 404:
                return []
            raise
        found, seen = [], set()
        for item in result.get("streams", []):
            source = media_url(item.get("url"))
            data = item.get("streamData") or {}
            torrent = data.get("torrent") or {}
            parsed = data.get("parsedFile") or {}
            hints = item.get("behaviorHints") or {}
            infohash = torrent.get("infoHash") or item.get("infoHash")
            infohash = infohash.lower() if isinstance(infohash, str) and re.fullmatch(r"[a-fA-F0-9]{40}", infohash) else ""
            file_index = torrent.get("fileIdx", torrent.get("fileIndex", item.get("fileIdx")))
            if type(file_index) is not int or file_index < 0:
                file_index = None
            if not source and not infohash:
                continue
            filename = clean(data.get("filename") or hints.get("filename"), 220)
            title = clean(data.get("folderName"), 220) or filename or clean(item.get("title"), 220) or identifier
            name = filename or title
            magnet = "magnet:?xt=urn:btih:" + infohash if infohash else ""
            candidate = indexed_link(torrent.get("magnetUri") or item.get("magnetUri"))
            if magnet and candidate.lower().startswith(magnet):
                magnet = candidate
            key = source or (infohash, file_index, filename)
            if key in seen:
                continue
            seen.add(key)
            ready = bool(source and ((data.get("service") or {}).get("cached") or data.get("library")))
            ticket = self.add_ticket((source, name, ready)) if source else None
            if infohash:
                identity = f"{infohash}:{file_index if file_index is not None else filename.casefold()}"
            else:
                identity = hashlib.sha256(source.encode()).hexdigest()
            found.append({
                "Title": title, "Tracker": clean(data.get("indexer") or data.get("addon")),
                "Size": data.get("size") or hints.get("videoSize") or 0,
                "Seeders": torrent.get("seeders"), "Peers": torrent.get("leechers", torrent.get("peers")),
                "PublishDate": release_date(data.get("publishDate") or torrent.get("publishDate")), "InfoHash": infohash,
                "homecinema_id": identity, "homecinema_aio": ticket, "homecinema_link": magnet,
                "homecinema_file_index": file_index, "homecinema_filename": filename,
                "homecinema_ready": ready, **release_description(title, filename, parsed),
            })
        return sorted(found, key=lambda row: not row["homecinema_ready"])

    def tracks(self, release, *, for_playback=False):
        if for_playback:
            read_timeout, time_limit = 8500000, 12
        elif release[2]:
            read_timeout, time_limit = 7500000, 9
        else:
            read_timeout, time_limit = 4500000, 6

        def probe():
            if not self.probe_slots.acquire(blocking=False):
                raise TimeoutError("Media probes busy")
            try:
                result = subprocess.run(
                    ["/usr/bin/ffprobe", "-v", "error", "-rw_timeout", str(read_timeout),
                     "-protocol_whitelist", input_protocols(release[0]), "-format_whitelist", INPUT_FORMATS,
                     "-analyzeduration", "300000", "-probesize", "524288", "-show_streams",
                     "-show_format", "-of", "json", release[0]],
                    capture_output=True, timeout=time_limit, check=True,
                )
                probe = json.loads(result.stdout)
                metadata = extract_metadata(probe, Path(release[1]).suffix.lower())
                metadata["homecinema_quality"] = verified_quality(metadata["ffprobe"])
                metadata["homecinema_audio_verified"] = True
                try:
                    duration = float(probe.get("format", {}).get("duration") or 0)
                except (TypeError, ValueError):
                    duration = 0
                metadata["duration"] = duration if math.isfinite(duration) and duration > 0 else None
                # Normalize ISO 639-2 using the existing release metadata helper.
                for track in metadata["ffprobe"]:
                    tags = track.get("tags", {})
                    if tags.get("language"):
                        tags["language_iso"] = language(tags["language"])
                return metadata
            except (subprocess.SubprocessError, ValueError):
                return None
            finally:
                self.probe_slots.release()

        # A retry often sees the same stream URL. Avoid waiting on a known
        # unreadable stream again until its temporary failure can expire.
        metadata = self.catalog.cached(("audio", release[0]), probe, 1800, empty_seconds=60, retry_empty=for_playback)
        if metadata is None:
            raise MediaUnavailable
        return metadata

    def player_session(self):
        with self.login_lock:
            if self.login and self.login[0] > time.monotonic():
                return self.login[1]
            result = json_request(
                AIO + "/jellyfin/Users/AuthenticateByName", 8,
                data={"Username": self.profile["uuid"], "Pw": self.profile["password"]},
                headers={"Authorization": CLIENT},
            )
            credential = {
                "Id": result["ServerId"], "ManualAddress": ORIGIN + "/jellyfin",
                "AccessToken": result["AccessToken"], "UserId": result["User"]["Id"],
                "DateLastAccessed": int(time.time() * 1000), "LastConnectionMode": 2,
            }
            self.login = (time.monotonic() + 900, credential)
            return credential


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        target = urlsplit(self.path)
        bridge = self.server.bridge
        try:
            if tmdb := TMDB_PATH.fullmatch(target.path):
                status, body = bridge.tmdb.get(tmdb["endpoint"], target.query)
                self.reply(body, status)
            elif SEARCH_PATH.fullmatch(target.path):
                args = parse_qs(target.query, max_num_fields=40)
                if get(args, "hc_count") == "1":
                    # Card discovery does not fan out into simultaneous torrent searches.
                    self.reply({"count": 0, "hints": []})
                else:
                    mode = get(args, "hc_pass")
                    if not mode and get(args, "Query"):
                        args.update(hc_unified=["1"], hc_listing=["1"])
                        self.reply(json_request(INDEXERS + target.path + "?" + urlencode(args, doseq=True), 32))
                        return
                    mode = mode or "primary"
                    if mode not in {"primary", "alternate", "indexers"}:
                        return self.reply({}, 400)
                    self.reply(bridge.search(args, mode))
            elif target.path == "/parser/catalog/anilist":
                query = clean(get(parse_qs(target.query, max_num_fields=8), "query"), 160)
                self.reply({"results": bridge.catalog.anime(query) if query else []})
            elif path := TICKET.fullmatch(target.path):
                self.serve_ticket(bridge, *path.groups(), target.query)
            else:
                self.reply({}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except TimeoutError:
            self.reply({}, 503)
        except MediaUnavailable:
            self.reply({}, 504)
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            self.reply({}, 502)

    def serve_ticket(self, bridge, action, ticket, filename, query):
        release = bridge.ticket(ticket)
        if not release or (filename is not None and action not in {"media", "episode-media"}):
            return self.reply({}, 404)
        if isinstance(release, EpisodeRequest):
            if action != "episode":
                return self.reply({}, 404)
            return self.reply({"files": bridge.episode_options(release)})
        if action == "episode":
            return self.reply({}, 404)
        local_episode = episode_stream(release[0])
        media_action = "episode-media" if local_episode else "media"
        media = f"{ORIGIN}/homecinema-aio/{media_action}/{ticket}/{quote(release[1], safe='')}"
        if action == "episode-media":
            if not local_episode:
                return self.reply({}, 404)
            self.send_response(200)
            self.send_header("X-Accel-Redirect", release[0].replace(TORRSERVER + "/stream/", "/_homecinema-episode-stream/", 1))
            self.end_headers()
            return
        if action == "tracks":
            return self.reply(bridge.tracks(release, for_playback=query == "playback=1"))
        if action == "native":
            # Media3 uses the signed, seekable original with every embedded track.
            return self.reply({"url": media if local_episode else release[0]})
        if action == "compatible":
            return self.compatible_stream(bridge, release, query)
        if action == "subtitle":
            return self.subtitle(bridge, release, query)
        if action == "media":
            if local_episode:
                return self.reply({}, 404)
            self.send_response(307)
            self.send_header("Location", release[0])
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        player = "/jellyfin/web/#/play/link?" + urlencode({"url": media, "name": release[1]})
        self.reply({"player": player, "credential": bridge.player_session()})

    def compatible_stream(self, bridge, release, query):
        args = parse_qs(query, max_num_fields=3)
        audio, start = get(args, "audio"), get(args, "start") or "0"
        mode = get(args, "mode") or "auto"
        if (mode not in {"auto", "copy", "compatible"} or not re.fullmatch(r"[0-9]{1,3}", audio)
                or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,3})?", start)):
            return self.reply({}, 400)
        try:
            metadata = bridge.tracks(release, for_playback=True)
        except MediaUnavailable:
            if mode != "compatible" or int(audio) != 0:
                raise
            metadata = {"ffprobe": [], "duration": None}
        streams = metadata["ffprobe"]
        tracks = [stream for stream in streams if stream["codec_type"] == "audio"]
        video = next((stream for stream in streams if stream["codec_type"] == "video"
                      and not stream.get("attached_pic")), {})
        can_copy = video.get("codec_name") in MP4_VIDEO
        if ((mode == "copy" and not can_copy) or int(audio) >= max(1, len(tracks))
                or (metadata["duration"] and float(start) >= metadata["duration"])):
            return self.reply({}, 422)
        if not bridge.play_slots.acquire(blocking=False):
            return self.reply({}, 503)
        try:
            encode = mode == "compatible" or not can_copy
            if encode and not bridge.encode_slot.acquire(blocking=False):
                return self.reply({}, 503)
            try:
                self.pipe_mp4(release[0], audio, start, video_output_args(video, mode))
            finally:
                if encode:
                    bridge.encode_slot.release()
        finally:
            bridge.play_slots.release()

    def subtitle(self, bridge, release, query):
        index = get(parse_qs(query, max_num_fields=1), "track")
        if not re.fullmatch(r"[0-9]{1,3}", index):
            return self.reply({}, 400)
        tracks = [track for track in bridge.tracks(release)["ffprobe"] if track["codec_type"] == "subtitle"]
        if int(index) >= len(tracks) or tracks[int(index)].get("codec_name") not in TEXT_SUBTITLE_CODECS:
            return self.reply({}, 404)
        if not bridge.probe_slots.acquire(blocking=False):
            return self.reply({}, 503)
        url = release[0]
        try:
            result = subprocess.run(
                ["/usr/bin/ffmpeg", "-nostdin", "-v", "error", "-rw_timeout", "10000000",
                 "-protocol_whitelist", input_protocols(url), "-format_whitelist", INPUT_FORMATS,
                 "-i", url, "-map", f"0:s:{int(index)}", "-c:s", "webvtt", "-fs", "4000000",
                 "-f", "webvtt", "pipe:1"],
                capture_output=True, timeout=35, check=True,
            )
        except subprocess.SubprocessError:
            raise MediaUnavailable from None
        finally:
            bridge.probe_slots.release()
        content = plain_subtitles(result.stdout)
        self.send_response(200)
        self.send_header("Content-Type", "text/vtt; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "private, max-age=900")
        self.end_headers()
        self.wfile.write(content)

    def pipe_mp4(self, url, audio, start, video_args):
        command = [
            "/usr/bin/ffmpeg", "-nostdin", "-loglevel", "error", "-rw_timeout", "15000000",
            "-protocol_whitelist", input_protocols(url), "-format_whitelist", INPUT_FORMATS,
            "-fflags", "+genpts", "-filter_threads", "1", "-threads", "2",
            "-ss", start, "-readrate", "1.5", "-i", url,
            "-map", "0:V:0", "-map", f"0:a:{int(audio)}?", *video_args,
            "-c:a", "aac", "-ac", "2", "-b:a", "192k", "-avoid_negative_ts", "make_zero",
            "-movflags", "empty_moov+default_base_moof+frag_keyframe", "-frag_duration", "1000000",
            "-f", "mp4", "pipe:1",
        ]
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            try:
                if not select.select([process.stdout], [], [], 28)[0]:
                    return self.reply({}, 504)
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    return self.reply({}, 502)
                self.connection.settimeout(120)
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                try:
                    while chunk:
                        self.wfile.write(chunk)
                        chunk = os.read(process.stdout.fileno(), 65536)
                except (OSError, TimeoutError):
                    pass
            finally:
                if process.poll() is None:
                    process.kill()

    def do_HEAD(self):
        match = TICKET.fullmatch(urlsplit(self.path).path)
        if match and match[1] in {"media", "episode-media"}:
            self.do_GET()
        else:
            self.send_error(404)

    def reply(self, body, status=200):
        payload = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    require_origin()
    credential = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/run/credentials")) / "aiostreams-profile"
    profile = json.loads(credential.read_text()) if credential.is_file() else {}
    if profile and not all(re.fullmatch(r"[a-zA-Z0-9._~=-]+", profile[key]) for key in ("uuid", "encryptedPassword")):
        raise ValueError("Invalid AIOStreams profile")
    with ThreadingHTTPServer(("127.0.0.1", 19095), Handler) as server:
        server.bridge = Bridge(profile)
        server.serve_forever()
