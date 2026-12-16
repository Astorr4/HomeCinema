from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import html
import ipaddress
import json
import os
import re
import subprocess
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen


SEARCH_PATH = "/api/v2.0/indexers/all/results"
JACRED = "http://127.0.0.1:9117"
PUBLIC_JACRED = os.environ.get("JACRED_URL", "https://jacred.su").rstrip("/")
KNABEN = "https://api.knaben.org/v1"
ALLOWED = {"query", "title", "title_original", "year", "is_serial", "genres", "category[]", "category"}
BTIH = re.compile(r"magnet:\?xt=urn:btih:([0-9a-f]{40}|[a-z2-7]{32})(?:&|$)", re.I)
QUALITY = re.compile(r"(?<!\w)(2160|1440|1080|720|576|480|360)[pi](?!\w)|(?<!\w)(4k|uhd)(?!\w)", re.I)
YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
FALLBACK_SLOTS = BoundedSemaphore(2)
PUBLIC_JACRED_SLOTS = BoundedSemaphore(4)


def text(value):
    return re.sub(r"[<>&\x00-\x1f\u202a-\u202e\u2066-\u2069]", " ", html.unescape(str(value or ""))).strip()[:350]


def number(value):
    try:
        return max(0, int(value))
    except (ValueError, TypeError, OverflowError):
        return 0


def timestamp(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).isoformat()
    except ValueError:
        return "1970-01-01T00:00:00Z"


def magnet(value):
    match = BTIH.match(str(value or "")[:8192])
    if not match:
        return "", ""
    peers = []
    for tracker in parse_qs(urlsplit(value).query, max_num_fields=100).get("tr", [])[:20]:
        try:
            url = urlsplit(tracker)
            host = url.hostname or ""
            if url.scheme not in {"udp", "https", "http"} or "." not in host or url.username:
                continue
            if host.rstrip(".").endswith((".arpa", ".internal", ".lan", ".local", ".localhost", ".localdomain")):
                continue
            try:
                if not ipaddress.ip_address(host).is_global:
                    continue
            except ValueError:
                pass
            peers.append(("tr", tracker))
        except ValueError:
            continue
    info_hash = match[1].lower()
    result = "magnet:?xt=urn:btih:" + info_hash
    return info_hash, result + ("&" + urlencode(peers) if peers else "")


def jacred(path, params):
    with urlopen(JACRED + path + "?" + urlencode(params, doseq=True), timeout=3) as response:
        return json.load(response)


def clean_streams(value):
    if not isinstance(value, list):
        return []
    streams = []
    for stream in value[:80]:
        if not isinstance(stream, dict):
            continue
        tags = stream.get("tags")
        tags = tags if isinstance(tags, dict) else {}
        streams.append({
            "codec_type": text(stream.get("codec_type")),
            "codec_name": text(stream.get("codec_name")),
            "channels": number(stream.get("channels")),
            "width": number(stream.get("width")),
            "height": number(stream.get("height")),
            "tags": {key: text(tags.get(key)) for key in ("title", "language")},
        })
    return streams


def clean_list(value):
    return [text(item) for item in value[:80] if isinstance(item, str) and text(item)] if isinstance(value, list) else []


@lru_cache(maxsize=128)
def public_jacred_releases(query, _window):
    response = subprocess.run(
        ["/usr/bin/curl", "--fail", "--silent", "--show-error", "--proto", "=https",
         "--ipv4", "--compressed", "--connect-timeout", "3", "--max-time", "5",
         "--retry", "1", "--retry-all-errors", "--retry-delay", "0", "--retry-max-time", "6",
         "--max-filesize", "8388608", PUBLIC_JACRED + SEARCH_PATH + "?" + query],
        capture_output=True, timeout=9, check=True,
    )
    releases = []
    for hit in (json.loads(response.stdout).get("Results") or [])[:160]:
        if not isinstance(hit, dict):
            continue
        info = hit.get("info")
        info = info if isinstance(info, dict) else {}
        seasons = info.get("seasons")
        releases.append({
            "Title": text(hit.get("Title")),
            "Tracker": text(hit.get("Tracker")) or "JacRed",
            "Size": number(hit.get("Size")),
            "Seeders": number(hit.get("Seeders")),
            "Peers": number(hit.get("Peers")),
            "PublishDate": timestamp(hit.get("PublishDate")),
            "MagnetUri": hit.get("MagnetUri"),
            "ffprobe": clean_streams(hit.get("ffprobe")),
            "languages": clean_list(hit.get("languages")),
            "info": {
                "quality": number(info.get("quality")),
                "relased": number(info.get("relased")),
                "videotype": text(info.get("videotype")),
                "name": text(info.get("name")),
                "originalname": text(info.get("originalname")),
                "sizeName": text(info.get("sizeName")),
                "voices": clean_list(info.get("voices")),
                "types": clean_list(info.get("types")),
                "seasons": [number(item) for item in seasons[:50]] if isinstance(seasons, list) else [],
            },
        })
    return releases


def native_releases(term, year):
    records = jacred("/api/v1.0/torrents", {"search": term})
    for hit in records[:120]:
        hit_year = number(hit.get("relased"))
        if year and hit_year and year != hit_year:
            continue
        streams = clean_streams(hit.get('ffprobe'))
        yield {
            "Title": text(hit.get("title")), "Tracker": text(hit.get("tracker")),
            "Size": number(hit.get("size")), "Seeders": number(hit.get("sid")),
            "Peers": number(hit.get("pir")), "PublishDate": timestamp(hit.get("createTime")),
            "MagnetUri": hit.get("magnet"), "ffprobe": streams,
            "languages": [text(value) for value in (hit.get("languages") or [])],
            "info": {"quality": number(hit.get("quality")), "relased": hit_year,
                     "voices": [text(value) for value in (hit.get("voices") or [])],
                     "videotype": text(hit.get("videotype")),
                     "types": [text(value) for value in (hit.get("types") or [])]},
        }


@lru_cache(maxsize=256)
def knaben_releases(term, media_type, year, _window):
    roots = {"1": [3000000], "2": [2000000]}.get(media_type, [2000000, 3000000])
    query = f"{term} {year}" if media_type == "1" and year and str(year) not in term else term
    request = {
        "query": query, "search_field": "title", "size": 10, "from": 0,
        "categories": [root + offset * 1000 for root in roots for offset in range(9)],
        "order_by": "seeders", "order_direction": "desc", "hide_unsafe": True, "hide_xxx": True,
    }
    result = subprocess.run(
        ["/usr/bin/curl", "--fail", "--silent", "--show-error", "--proto", "=https",
         "--ipv4", "--compressed", "--connect-timeout", "3", "--max-time", "5", "--retry", "1",
         "--retry-all-errors", "--retry-delay", "0", "--retry-max-time", "8",
         "--max-filesize", "2097152", "--json", "@-", KNABEN],
        input=json.dumps(request), capture_output=True, text=True, timeout=11, check=True,
    )
    releases = []
    for hit in (json.loads(result.stdout).get("hits") or [])[:20]:
        title = text(hit.get("title"))
        quality = QUALITY.search(title)
        release_year = YEAR.search(title)
        releases.append({
            "Title": title, "Tracker": "Knaben", "MagnetUri": hit.get("magnetUrl"),
            "Size": number(hit.get("bytes")), "Seeders": number(hit.get("seeders")),
            "Peers": number(hit.get("peers")), "PublishDate": timestamp(hit.get("date")),
            "info": {"quality": number(quality[1] or "2160") if quality else 0,
                     "relased": number(release_year[0]) if release_year else 0,
                     "voices": []},
        })
    return releases


def filter_movie_year(releases, year):
    for release in releases:
        release_year = number((release.get("info") or {}).get("relased"))
        if not year or not 1900 <= release_year <= 2099 or abs(release_year - year) <= 1:
            yield release


def unique_releases(releases):
    seen = set()
    result = []
    for release in releases:
        try:
            info_hash, link = magnet(release["MagnetUri"])
        except (ValueError, TypeError):
            continue
        if not link or not release["Title"] or info_hash in seen:
            continue
        seen.add(info_hash)
        result.append({**release, "MagnetUri": link})
    return result


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        target = urlsplit(self.path)
        if target.path != SEARCH_PATH:
            self.send_error(404)
            return
        try:
            params = {name.lower(): values for name, values in parse_qs(target.query, max_num_fields=48).items()
                      if name.lower() in ALLOWED}
            params.setdefault("is_serial", ["0"])
            if len(target.query) > 4000:
                raise ValueError("Query too long")
        except ValueError:
            self.send_error(400)
            return
        try:
            try:
                payload = jacred(SEARCH_PATH, params)
            except (OSError, ValueError):
                payload = {"Results": []}
            media_type = params["is_serial"][0]
            year = number(params.get("year", ["0"])[0])
            movie_year = year if media_type == "1" and 1900 <= year <= 2099 else 0
            local_results = list(filter_movie_year(payload.get("Results") or [], movie_year))
            external = []
            card = media_type in {"1", "2"} and bool(params.get("title_original") or params.get("title"))
            if len(params) > 1 and (card or not local_results) and PUBLIC_JACRED_SLOTS.acquire(blocking=False):
                try:
                    query = urlencode(sorted(params.items()), doseq=True)
                    external = list(filter_movie_year(public_jacred_releases(query, int(monotonic()) // 300), movie_year))
                except (OSError, ValueError, subprocess.SubprocessError) as error:
                    print(f"Public JacRed lookup failed: {type(error).__name__}", flush=True)
                finally:
                    PUBLIC_JACRED_SLOTS.release()
            payload["Results"] = unique_releases([*local_results, *external])
            if not payload["Results"]:
                original = text(params.get("title_original", [""])[0])
                term = original or text(params.get("query", params.get("title", [""]))[0])
                if 2 <= len(term) <= 160:
                    try:
                        results = unique_releases(native_releases(term, movie_year))
                    except (OSError, ValueError):
                        results = []
                    if not results and FALLBACK_SLOTS.acquire(blocking=False):
                        try:
                            hits = knaben_releases(term, media_type, movie_year, int(monotonic()) // 300)
                            results = unique_releases(filter_movie_year(hits, movie_year))
                        except (OSError, ValueError, subprocess.SubprocessError) as error:
                            print(f"Knaben fallback failed: {type(error).__name__}", flush=True)
                        finally:
                            FALLBACK_SLOTS.release()
                    payload["Results"] = results
        except (OSError, ValueError):
            self.send_error(502)
            return
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


ThreadingHTTPServer(("127.0.0.1", 19092), Handler).serve_forever()
