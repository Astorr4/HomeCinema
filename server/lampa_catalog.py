from collections import Counter, OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import hmac
import re
import secrets
import threading
import time
import unicodedata
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.error import HTTPError, URLError
from homecinema_config import ORIGIN, SITE_HOST, JACKETT
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

ANILIST = "https://graphql.anilist.co"
ANILIST_QUERY = """
query ($query: String!) {
  Page(perPage: 12) {
    media(search: $query, type: ANIME, isAdult: false) {
      id idMal title { romaji english native } synonyms
      coverImage { large } description(asHtml: false)
      format episodes duration countryOfOrigin averageScore nextAiringEpisode { episode }
      startDate { year month day }
      externalLinks { url }
    }
  }
}
"""
AUDIO_LANGUAGES = {
    "rus": "ru", "russian": "ru", "eng": "en", "english": "en", "jpn": "ja",
    "japanese": "ja", "chi": "zh", "zho": "zh", "chinese": "zh", "mandarin": "zh", "cantonese": "yue",
    "kor": "ko", "korean": "ko", "fre": "fr", "fra": "fr", "french": "fr",
    "ger": "de", "deu": "de", "german": "de", "spa": "es", "spanish": "es", "ita": "it", "italian": "it",
    "por": "pt", "portuguese": "pt", "ukr": "uk", "ukrainian": "uk", "kaz": "kk", "kazakh": "kk",
    "pol": "pl", "polish": "pl", "tur": "tr", "turkish": "tr", "hin": "hi", "hindi": "hi",
    "tha": "th", "thai": "th", "ara": "ar", "arabic": "ar", "tam": "ta", "tamil": "ta",
    "tel": "te", "telugu": "te", "und": "", "mul": "", "zxx": "",
}
COUNTRY_LANGUAGES = {"JP": "ja", "CN": "zh", "TW": "zh", "KR": "ko"}
MAGNET = re.compile(r"magnet:\?xt=urn:btih:(?:[0-9a-f]{40}|[a-z2-7]{32})(?:&|$)", re.I)
ANIME_EPISODE = re.compile(r"\s[-–]\s(\d{1,4})(?:v\d+)?(?:[-–](\d{1,4}))?(?=\s*[\[(]|\.[a-z]{3}$|$)", re.I)
SEASON = re.compile(r"(?<![a-z0-9])s(\d{1,2})(?:(?:\s*-\s*s?)(\d{1,2}))?(?=e\d|\W|$)|(?:season|сезон)\s*:?\s*(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?", re.I)
SEASONS_BEFORE_LABEL = re.compile(r"(?<![\d.])(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\s+сезон(?:ы|ов|а)?\b", re.I)
EPISODE = re.compile(r"(?<![a-z0-9])s\d{1,2}[ ._-]*e(\d{1,4})(?:\s*(?:e|[-–]e?)(\d{1,4}))?|\b(?:серия|серии|episodes?|ep)\s*:?\s*(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?", re.I)
EPISODES_BEFORE_LABEL = re.compile(r"(?<![\d.])(\d{1,4})(?:\s*[-–]\s*(\d{1,4}))?\s*(?:серий|серии|серия|episodes?)\b", re.I)
CROSS = re.compile(r"(?<!\d)(\d{1,2})x(\d{1,4})(?!\d)")
CAPITULO = re.compile(r"\bcap\.\s*(\d{1,2})(\d{2})\b", re.I)
CLIP = re.compile(r"\b(?:trailer|reaction|featurette|best of|trailer reaction|трейлер|тизер|реакция|нарезка|обзор)\b", re.I)
PICTURE_SIZE = re.compile(r"(?<![a-z0-9])(?:(4320|2160|1440|1080|720|576|540|480|360|240|144)[pi]|8k|4k|uhd)(?![a-z0-9])", re.I)
CAM_SOURCE = re.compile(r"(?<![a-z0-9])(?:hdcam|camrip|cam|hdts|hdtc|telesync|telecine|ts|tc)(?![a-z0-9])", re.I)


def clean(value, size=240):
    if not isinstance(value, str):
        return ""
    return re.sub(r"[<>&\x00-\x1f\u202a-\u202e\u2066-\u2069]", " ", value).strip()[:size]


def fold(value):
    normalized = unicodedata.normalize("NFKC", value).casefold().replace("ё", "е").replace("эй", "ей")
    return " ".join(re.sub(r"[^\w]+|_", " ", normalized).split())


def variants(values, limit=6):
    seen = set()
    result = []
    for value in values:
        text = clean(value)
        for option in (text, re.sub(r"(?i)эй", "ей", text).replace("ё", "е").replace("Ё", "Е")):
            key = option.casefold()
            if key and key not in seen:
                seen.add(key)
                result.append(option)
    return result[:limit]


def language(value):
    code = str(value or "").lower().strip().split("-", 1)[0].split("_", 1)[0]
    return AUDIO_LANGUAGES.get(code, code) if re.fullmatch(r"[a-z]{2,3}", code) or code in AUDIO_LANGUAGES else ""


def audio_tracks(release):
    return [s for s in release.get("ffprobe") or [] if s.get("codec_type") == "audio"]


def audio_state(release, original, checking=False):
    tracks = audio_tracks(release)
    languages = [language(s.get("tags", {}).get("language")) for s in tracks]
    if "ru" in languages or "ru" in release.get("languages", []):
        state = "russian"
    elif original and original in languages:
        state = "original"
    elif checking:
        state = "checking"
    elif tracks and all(languages):
        state = "other"
    else:
        state = "unknown"
    return {**release, "languages": sorted({tag for tag in languages if tag} | set(release.get("languages", []))),
            "homecinema_audio": state}


def audio_score(release):
    tracks = audio_tracks(release)
    rus = [s for s in tracks if language(s.get("tags", {}).get("language")) == "ru"]
    return bool(rus), sum(bool(s.get("tags", {}).get("title", "").strip()) for s in rus), len(rus), len(tracks)


def release_numbers(title):
    seasons = []
    episodes = []
    before_label = list(SEASONS_BEFORE_LABEL.finditer(title))
    for found in SEASON.finditer(title):
        if any(label.start() <= found.start() < label.end() for label in before_label):
            continue
        first = int(found[1] or found[3])
        end = int(found[2] or found[4] or first)
        seasons.extend(range(first, min(end, first + 30) + 1))
    for found in before_label:
        first = int(found[1])
        end = int(found[2] or first)
        seasons.extend(range(first, min(end, first + 30) + 1))
    for found in EPISODE.finditer(title):
        first = int(found[1] or found[3])
        end = int(found[2] or found[4] or first)
        episodes.extend(range(first, min(end, first + 500) + 1))
    for found in EPISODES_BEFORE_LABEL.finditer(title):
        first = int(found[1])
        end = int(found[2] or first)
        episodes.extend(range(first, min(end, first + 500) + 1))
    cross = CROSS.search(title)
    if cross:
        seasons.append(int(cross[1]))
        episodes.append(int(cross[2]))
    if not seasons and not episodes and (chapter := CAPITULO.search(title)):
        seasons.append(int(chapter[1]))
        episodes.append(int(chapter[2]))
    return sorted(set(seasons)), sorted(set(episodes))


def release_link(item, make_ticket):
    for field in ("MagnetUri", "Link"):
        value = item.get(field)
        if isinstance(value, str) and len(value) <= 8192 and MAGNET.match(value) and not re.search(r"[\x00-\x1f<>]", value):
            return {"MagnetUri": value, "Link": value}
    raw = item.get("Link")
    if not isinstance(raw, str) or len(raw) > 8192:
        return None
    target = urlsplit(raw)
    if (target.hostname in {urlsplit(JACKETT).hostname, "127.0.0.1", "localhost", SITE_HOST}
            and re.fullmatch(r"/dl/[a-zA-Z0-9_.-]+/?", target.path) and ".." not in target.path):
        args = parse_qs(target.query, max_num_fields=6)
        if "path" in args and set(args).issubset({"path", "file", "jackett_apikey", "apikey"}):
            return {"Link": make_ticket(target.path, args)}
    return None


def normalize(row, extract, make_ticket, link=None):
    if not isinstance(row, dict):
        return None
    title = clean(row.get("Title"), 600)
    tracker = clean(row.get("Tracker"), 200)
    try:
        link = link or release_link(row, make_ticket)
    except ValueError:
        return None
    if not title or not tracker or not link:
        return None
    item = {"Title": title, "Tracker": tracker, **link}
    imdb = re.fullmatch(r"(?:tt)?([0-9]{5,12})", str(row.get("Imdb") or ""))
    if imdb:
        item["homecinema_imdb"] = int(imdb[1])
    if re.fullmatch(r"[0-9a-f]{40}", str(row.get("InfoHash") or ""), flags=re.I):
        item["InfoHash"] = row["InfoHash"].lower()
    for key in ("Size", "Peers", "Seeders"):
        value = row.get(key)
        item[key] = max(0, value) if type(value) is int else 0
    now = row.get("PublishDate")
    if isinstance(now, str):
        item["PublishDate"] = re.sub(r"[^a-zA-Z0-9/ :+.-]", "", now)[:60]
    probe = row.get("ffprobe")
    if isinstance(probe, list) and probe:
        try:
            item.update(extract({"streams": probe}))
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    seasons, episodes = release_numbers(title)
    item["homecinema_seasons"] = seasons
    item["homecinema_episodes"] = episodes
    return item


def release_quality(releases):
    """Summarize the best video quality indicated by matching indexed releases."""
    best = 0
    has_cam = False
    for release in releases:
        title = release["Title"]
        if CAM_SOURCE.search(title):
            has_cam = True
            continue
        decoded = 0
        for track in release.get("ffprobe") or []:
            if track.get("codec_type") != "video" or track.get("attached_pic"):
                continue
            width = track.get("width", 0)
            height = track.get("height", 0)
            for label, pixels, lines in ((4320, 7200, 4000), (2160, 3600, 2000), (1440, 2500, 1400),
                                         (1080, 1800, 1000), (720, 1200, 690), (576, 0, 560), (540, 960, 520),
                                         (480, 640, 450), (360, 480, 340), (240, 320, 220)):
                if (pixels and width >= pixels) or height >= lines:
                    decoded = max(decoded, label)
                    break
        tagged = max((int(match[1] or ("4320" if match[0].lower() == "8k" else "2160"))
                      for match in PICTURE_SIZE.finditer(title)), default=0)
        best = max(best, decoded or tagged)
    return {4320: "8K", 2160: "4K"}.get(best, f"{best}p") if best else "CAM" if has_cam else ""


def title_hints(releases):
    counts = Counter()
    names = {}
    for item in releases:
        fragments = item["Title"].split(" / ")
        if len(fragments) < 2:
            continue
        seen = set()
        for fragment in fragments[:3]:
            label = re.split(r"\s*\[|\s*\(\d{4}\)|\s+[sS]\d|\s+(?:Season|Сезон)\s",
                             fragment, maxsplit=1)[0]
            for name in re.split(r"\s*[()]\s*", label):
                name = name.strip()
                key = fold(name)
                if key in seen or not (3 <= len(name) <= 95 and 1 <= len(key.split()) <= 12
                                       and re.search(r"[A-Za-zА-Яа-яЁё]", name)):
                    continue
                seen.add(key)
                names.setdefault(key, name)
                counts[key] += 1
    ranked = sorted(counts, key=lambda key: (-counts[key], -len(key.split())))
    return [names[key] for key in ranked[:4]]


class ReleaseSearch:
    def __init__(self, catalog, jobs, deadline, providers, aliases, args):
        self.catalog = catalog
        self.jobs = jobs
        self.deadline = deadline
        self.providers = providers
        self.aliases = aliases
        self.args = args
        self.completed_jobs = None
        self.collected = None

    def snapshot(self, timeout=0, final=False):
        futures = [future for _, future in self.jobs]
        if final:
            wait(futures, timeout=max(0, self.deadline - time.monotonic()))
        elif timeout and not any(future.done() for future in futures):
            waiting = min(timeout, max(0, self.deadline - time.monotonic()))
            wait(futures, timeout=waiting, return_when=FIRST_COMPLETED)
        finished = final
        if finished:
            for future in futures:
                future.cancel()
        completed = [(name, future) for name, future in self.jobs if future.done()]
        if self.completed_jobs != completed:
            self.collected = self.catalog.collect_releases(
                completed, self.providers, self.aliases, self.args
            )
            self.completed_jobs = completed
        rows, sources = self.collected
        pending = 0 if finished else len(futures) - len(completed)
        return rows, sources, pending


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Catalog:
    def __init__(self, request, jacred, jackett, key, extract, identify, prowlarr="", prowlarr_key=""):
        self.request = request
        self.jacred = jacred
        self.jackett = jackett
        self.key = key
        self.prowlarr = prowlarr.rstrip("/")
        self.prowlarr_key = prowlarr_key
        self.extract = extract
        self.identify = identify
        # A slow indexer must not occupy the workers that query the other providers.
        self.pools = {
            "prowlarr": ThreadPoolExecutor(max_workers=2),
            "jackett": ThreadPoolExecutor(max_workers=6),
            "jacred": ThreadPoolExecutor(max_workers=2),
        }
        self.active = threading.BoundedSemaphore(6)
        self.cache = OrderedDict()
        self.tickets = OrderedDict()
        self.torrent_payloads = OrderedDict()
        self.ticket_secret = secrets.token_bytes(32)
        self.lock = threading.Lock()
        self.jacred_available_at = 0

    def make_ticket(self, path, args):
        upstream = path + "?" + urlencode({k: args[k][0] for k in ("path", "file") if k in args})
        return self.issue_ticket("jackett", upstream)

    def issue_ticket(self, source, upstream):
        token = hmac.new(self.ticket_secret, (source + upstream).encode(), hashlib.sha256).hexdigest()[:48]
        with self.lock:
            self.tickets.pop(token, None)
            self.tickets[token] = (time.monotonic() + 40 * 60, source, upstream)
            while len(self.tickets) > 4000:
                self.tickets.popitem(last=False)
        return ORIGIN + "/parser/catalog/torrent/" + token

    def torrent(self, token):
        with self.lock:
            entry = self.tickets.get(token)
            saved = self.torrent_payloads.pop(token, None)
        if not entry or entry[0] <= time.monotonic():
            return None
        if saved and saved[0] > time.monotonic():
            return saved[1]
        _, source, path = entry
        if source == "prowlarr":
            upstream = self.prowlarr + path + "&" + urlencode({"apikey": self.prowlarr_key})
            opener = build_opener(ProxyHandler({}), NoRedirect())
            request = Request(upstream)
        else:
            upstream = self.jackett + path + "&" + urlencode({"jackett_apikey": self.key})
            opener = build_opener(ProxyHandler({}))
            request = Request(upstream)
        try:
            with opener.open(request, timeout=10) as response:
                payload = response.read(2 * 1024 * 1024 + 1)
        except HTTPError as error:
            with error:
                location = error.headers.get("Location", "")
                if source == "prowlarr" and 300 <= error.code < 400 and MAGNET.match(location):
                    if len(location) <= 8192 and not re.search(r"[\x00-\x1f<>]", location):
                        return location
            raise
        if not 24 <= len(payload) <= 2 * 1024 * 1024 or not payload.startswith(b"d"):
            raise ValueError("Invalid torrent")
        return payload

    def torrent_magnet(self, url):
        prefix = "http://127.0.0.1:19091/parser/catalog/torrent/"
        if not url.startswith(prefix):
            return None
        token = url[len(prefix):]
        with self.lock:
            entry = self.tickets.get(token)
        if not entry or entry[1] != "prowlarr":
            return None
        payload = self.torrent(token)
        if isinstance(payload, str):
            return payload
        if payload is not None:
            # Hand the downloaded metainfo to the local TorrServer request once.
            self.remember_torrent(token, payload)
        return None

    def remember_torrent(self, token, payload):
        with self.lock:
            self.torrent_payloads[token] = (time.monotonic() + 30, payload)
            while len(self.torrent_payloads) > 12:
                self.torrent_payloads.popitem(last=False)

    def prowlarr_release(self, row):
        if not isinstance(row, dict) or row.get("protocol") != "torrent":
            return None
        index = row.get("indexerId")
        for field in ("magnetUrl", "downloadUrl"):
            raw = row.get(field)
            if not isinstance(raw, str) or len(raw) > 8192:
                continue
            if MAGNET.match(raw) and not re.search(r"[\x00-\x1f<>]", raw):
                link = {"MagnetUri": raw, "Link": raw}
                break
            try:
                target = urlsplit(raw)
                base = urlsplit(self.prowlarr)
                route = f"/{index}/download"
                if type(index) is not int or index < 1 or target.path != base.path + route:
                    continue
                args = parse_qs(target.query, max_num_fields=6)
                encoded = args.get("link", [""])[0]
                if not re.fullmatch(r"[a-zA-Z0-9_-]+", encoded):
                    continue
                link = {"Link": self.issue_ticket("prowlarr", route + "?" + urlencode({
                    "link": encoded, "file": clean(row.get("title"), 240),
                }))}
                break
            except ValueError:
                continue
        else:
            return None
        mapped = {
            "Title": row.get("title"), "Tracker": row.get("indexer"), "Size": row.get("size"),
            "InfoHash": row.get("infoHash"), "Seeders": row.get("seeders"), "Peers": row.get("leechers"),
            "PublishDate": row.get("publishDate"), "Imdb": row.get("imdbId"),
        }
        return normalize(mapped, self.extract, self.make_ticket, link)

    def cached(self, key, load, seconds, *, refresh=False, empty_seconds=None, retry_empty=False):
        with self.lock:
            saved = self.cache.get(key)
            if not refresh and saved is not None and saved[0] > time.monotonic() and (saved[1] or not retry_empty):
                self.cache.move_to_end(key)
                return saved[1]
        data = load()
        if empty_seconds is not None and not data:
            seconds = empty_seconds
        with self.lock:
            self.cache[key] = (time.monotonic() + seconds, data)
            self.cache.move_to_end(key)
            while len(self.cache) > 384:
                self.cache.popitem(last=False)
        return data

    def upstream(self, source, query, search_type="search"):
        if source == "prowlarr":
            def load_prowlarr():
                params = urlencode({"query": query, "type": search_type, "indexerIds": -2})
                rows = self.request(self.prowlarr + "/api/v1/search?" + params, 25,
                                    headers={"X-Api-Key": self.prowlarr_key})
                if not isinstance(rows, list):
                    raise ValueError("Invalid Prowlarr search response")
                return [item for row in rows if (item := self.prowlarr_release(row)) is not None]
            try:
                return True, self.cached(("releases", source, search_type, query.casefold()), load_prowlarr, 150)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                return False, []
        route = "/api/v2.0/indexers/all/results?"
        if source == "jacred":
            base = self.jacred
            params = {"apikey": "", "Query": query}
            headers = {}
        else:
            base = self.jackett
            params = {"apikey": self.key, "Query": query}
            headers = {}
        try:
            def load():
                if source == "jacred":
                    with self.lock:
                        if time.monotonic() < self.jacred_available_at:
                            raise OSError("JacRed rate limit")
                try:
                    data = self.request(base + route + urlencode(params), 10, headers=headers)
                except HTTPError as error:
                    if source == "jacred" and error.code == 429:
                        retry = error.headers.get("Retry-After", "")
                        delay = int(retry) if re.fullmatch(r"[0-9]{1,6}", retry) else 60
                        with self.lock:
                            self.jacred_available_at = max(self.jacred_available_at, time.monotonic() + delay)
                    raise
                except (URLError, TimeoutError):
                    if source == "jacred":
                        with self.lock:
                            self.jacred_available_at = time.monotonic() + 60
                    raise
                return [item for row in (data.get("Results") or [])
                        if (item := normalize(row, self.extract, self.make_ticket)) is not None]
            return True, self.cached(("releases", source, query.casefold()), load, 150)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False, []

    def start_releases(self, query, args):
        aliases = variants(
            [query, *args.get("title", [])[:1], *args.get("title_original", [])[:1],
             *args.get("hc_alias", [])[:7]], 6
        )
        aliases = variants([*aliases[:3], *(re.sub(r"(?<=\w)[‐–—-](?=\w)", " ", a) for a in aliases[:3]),
                            *aliases[3:]], 9)
        if not aliases:
            return ReleaseSearch(self, [], time.monotonic(), [], [], args)
        queries = aliases
        year = args.get("year", [""])[0]
        season = args.get("hc_season", [""])[0]
        episode = args.get("hc_episode", [""])[0]
        if re.fullmatch(r"[0-9]{1,2}", season) and re.fullmatch(r"[0-9]{1,4}", episode):
            names = list(dict.fromkeys(
                filter(None, (clean(query), clean(args.get("title_original", [""])[0])))
            ))
            episode_tag = f"S{int(season):02}E{int(episode):02}"
            scoped = [f"{name} {tag}" for name in names for tag in (episode_tag, f"S{int(season):02}")]
            queries = list(dict.fromkeys([*aliases[:2], *scoped, *aliases[2:]]))
        if re.fullmatch(r"(?:19|20)[0-9]{2}", year):
            queries = list(dict.fromkeys([*queries, *(f"{name} {year}" for name in aliases[:2])]))
        if not self.active.acquire(blocking=False):
            raise TimeoutError("Search queue is busy")

        providers = ["jacred"]
        if self.jackett and self.key:
            providers.append("jackett")
        if self.prowlarr and self.prowlarr_key:
            providers.insert(0, "prowlarr")
        deadline = time.monotonic() + (27 if self.prowlarr_key else 13)

        jobs = []
        try:
            imdb = args.get("hc_imdb", [""])[0]
            media_type = args.get("is_serial", [""])[0]
            if "prowlarr" in providers and re.fullmatch(r"tt[0-9]{5,12}", imdb) and media_type in ("1", "2"):
                jobs.append(("prowlarr", self.pools["prowlarr"].submit(
                    self.upstream, "prowlarr", f"{{imdbid:{imdb}}}", "tvsearch" if media_type == "2" else "movie"
                )))
            for alias in queries:
                for source in providers:
                    jobs.append((source, self.pools[source].submit(self.upstream, source, alias)))
        finally:
            # Queued and running provider calls continue to count against the
            # limit even if the viewer closes the search.
            outstanding = len(jobs)
            lock = threading.Lock()

            def finish(_):
                nonlocal outstanding
                with lock:
                    outstanding -= 1
                    if not outstanding:
                        self.active.release()

            if jobs:
                for _, future in jobs:
                    future.add_done_callback(finish)
            else:
                self.active.release()
        return ReleaseSearch(self, jobs, deadline, providers, aliases, args)

    def releases(self, query, args):
        releases, sources, _ = self.start_releases(query, args).snapshot(final=True)
        return releases, sources

    def collect_releases(self, requests, providers, aliases, args):
        if not aliases:
            return [], {}
        states = dict.fromkeys(providers, False)
        indexed = {}
        anime = args.get("hc_anime") == ["1"] or any(re.search(r"[\u3040-\u30ff]", alias) for alias in aliases)
        matches = {" " + fold(alias) + " " for alias in aliases if len(fold(alias)) >= 2}
        tv = args.get("is_serial", [""])[0] == "2"
        year = args.get("year", [""])[0]
        season = args.get("hc_season", [""])[0]
        episode = args.get("hc_episode", [""])[0]
        imdb = re.fullmatch(r"tt([0-9]{5,12})", args.get("hc_imdb", [""])[0])
        for name, result in requests:
            if result.cancelled():
                continue
            available, rows = result.result()
            states[name] |= available
            for item in rows:
                title = " " + fold(item["Title"]) + " "
                matching_aliases = [alias for alias in matches if alias in title]
                release_imdb = item.get("homecinema_imdb")
                id_match = imdb and release_imdb == int(imdb[1])
                if imdb and release_imdb and not id_match:
                    continue
                if not matching_aliases and not id_match:
                    continue
                main_title = max(matching_aliases, key=len, default="")
                remainder = title.replace(main_title, " ", 1) if main_title else title
                if CLIP.search(remainder):
                    continue
                if not tv and not id_match and re.fullmatch(r"(?:19|20)\d{2}", year):
                    released = re.search(r"\b((?:19|20)\d{2})\b", remainder)
                    if released and abs(int(released[1]) - int(year)) > 1:
                        continue
                seasons = item["homecinema_seasons"]
                episodes = item["homecinema_episodes"]
                if anime and tv and not episodes and (match := ANIME_EPISODE.search(item["Title"])):
                    first = int(match[1])
                    end = int(match[2] or first)
                    episodes = list(range(first, min(end, first + 500) + 1))
                    item = {**item, "homecinema_episodes": episodes}
                if anime and tv:
                    item = {**item, "homecinema_anime": True}
                if season.isdecimal() and seasons and int(season) not in seasons:
                    continue
                if episode.isdecimal() and episodes and int(episode) not in episodes:
                    continue
                if args.get("hc_media") == ["movie"]:
                    if not id_match and seasons:
                        continue
                    item = {**item, "homecinema_movie_names": aliases}
                key = self.identify(item)
                previous = indexed.get(key)
                if previous is None:
                    indexed[key] = {**item, "homecinema_search_sources": [name]}
                    continue
                best, alternate = sorted((item, previous), key=audio_score, reverse=True)
                trackers = sorted(set((item["Tracker"] + "," + previous["Tracker"]).split(",")))
                merged = {**alternate, **best, "Seeders": max(item["Seeders"], previous["Seeders"]),
                          "Peers": max(item["Peers"], previous["Peers"]),
                          "homecinema_search_sources": sorted(set(previous["homecinema_search_sources"]) | {name}),
                          "Tracker": ", ".join(sorted(set(t.strip() for t in trackers if t.strip())))}
                if merged.get("MagnetUri"):
                    merged["Link"] = merged["MagnetUri"]
                indexed[key] = merged
        releases = sorted(indexed.values(), key=lambda item: (-item["Seeders"], item["Title"]))
        all_results = episode.isdecimal() or args.get("hc_listing") == ["1"]
        return (releases if all_results else releases[:300]), states

    def anime(self, query):
        def load():
            data = self.request(ANILIST, 7, data={"query": ANILIST_QUERY, "variables": {"query": query}},
                                headers={"User-Agent": "HomeCinema/1.0", "Accept": "application/json"})
            result = []
            for item in data["data"]["Page"]["media"]:
                titles = item.get("title") or {}
                aliases = variants([titles.get("romaji"), titles.get("english"), titles.get("native"),
                                    *(item.get("synonyms") or [])], 12)
                if not aliases or type(item.get("id")) is not int:
                    continue
                poster = (item.get("coverImage") or {}).get("large") or ""
                parsed = urlsplit(poster)
                if parsed.scheme != "https" or parsed.hostname != "s4.anilist.co":
                    poster = ""
                known = {}
                for ref in item.get("externalLinks") or []:
                    url = ref.get("url") or ""
                    match = re.fullmatch(r"https://(?:www\.)?themoviedb\.org/(tv|movie)/(\d+)(?:[-/?].*)?", url)
                    if match:
                        known = {"media_type": match[1], "id": int(match[2])}
                        break
                date = item.get("startDate") or {}
                year = date.get("year")
                if type(year) is int and 1900 <= year < 2100:
                    date_value = f"{year:04d}-{date.get('month') or 1:02d}-{date.get('day') or 1:02d}"
                else:
                    date_value = ""
                overview = re.sub(r"<[^>]*>", " ", item.get("description") or "")
                result.append({"id": item["id"], "name": aliases[0], "aliases": aliases,
                               "overview": clean(overview, 1000), "date": date_value,
                               "format": "movie" if item.get("format") == "MOVIE" else "tv",
                               "language": COUNTRY_LANGUAGES.get(item.get("countryOfOrigin"), ""),
                               "episodes": item.get("episodes") or max(0, (item.get("nextAiringEpisode") or {}).get("episode", 1) - 1),
                               "duration": item.get("duration"),
                               "rating": item["averageScore"] / 10 if type(item.get("averageScore")) is int else None,
                               "poster": poster, "tmdb": known})
            return result
        return self.cached(("ani", fold(query)), load, 240)
