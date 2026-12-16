from contextlib import closing
import http.client
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from urllib.parse import parse_qsl, urlencode
from urllib.request import Request, urlopen

HOST = "api.themoviedb.org"
DNS_ENDPOINT = "https://cloudflare-dns.com/dns-query"
PATH = re.compile(
    r"/homecinema-tmdb/(?P<endpoint>(?:search|discover|movie|tv|person|find|collection|genre|"
    r"trending|configuration|company|network|watch|keyword)(?:/[a-zA-Z0-9_-]+){0,6})"
)
MAX_RESPONSE = 8 * 1024 * 1024
MAX_IMAGE_RESPONSE = 16 * 1024 * 1024
IMAGE_PATH = re.compile(
    r"/homecinema-image/(?P<endpoint>t/p/[A-Za-z0-9_]{2,30}/"
    r"[A-Za-z0-9_.-]{1,160}\.(?:jpg|jpeg|png|webp|avif|gif|svg))",
    re.I,
)


class TmdbConnection(http.client.HTTPSConnection):
    def __init__(self, address, context, host):
        super().__init__(host, timeout=5, context=context)
        self.address = address

    def connect(self):
        with socket.create_connection((self.address, self.port), timeout=1.5) as raw:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
            self.sock.settimeout(self.timeout)


def request_json(url, timeout, headers):
    with urlopen(Request(url, headers=headers), timeout=timeout) as response:
        return json.load(response)


class Tmdb:
    def __init__(self, cache, request=request_json, host=HOST):
        self.host = host
        self.request = request
        self.cache = cache
        self.context = ssl.create_default_context()
        self.addresses = ()
        self.expires = 0
        self.dns_lock = threading.Lock()
        self.active = threading.BoundedSemaphore(16)

    def resolve(self):
        with self.dns_lock:
            now = time.monotonic()
            if self.expires > now:
                return self.addresses

            try:
                addresses = self.resolve_public_addresses()
            except (OSError, ValueError):
                if self.addresses and now < self.expires + 600:
                    return self.addresses
                raise
            self.addresses = tuple(addresses)
            self.expires = now + min(addresses.values())
            return self.addresses

    def resolve_public_addresses(self):
        query = urlencode({"name": self.host, "type": "A"})
        answer = self.request(DNS_ENDPOINT + "?" + query, 2.5,
                              headers={"Accept": "application/dns-json"}).get("Answer", [])
        names = {self.host}
        for _ in range(8):
            aliases = {
                entry["data"].rstrip(".").lower() for entry in answer
                if entry.get("type") == 5 and entry.get("name", "").rstrip(".").lower() in names
            }
            if aliases <= names:
                break
            names.update(aliases)
        addresses = {}
        for entry in answer:
            if entry.get("type") == 1 and entry.get("name", "").rstrip(".").lower() in names:
                address = ipaddress.IPv4Address(entry["data"])
                if address.is_global:
                    addresses[str(address)] = min(600, max(10, int(entry["TTL"])))
        if not addresses:
            raise OSError("TMDB hostname unavailable")
        return addresses

    def get(self, endpoint, query):
        if len(query) > 4000:
            raise ValueError("Invalid TMDB query")
        # Lampa uses a public API key. Forward it only to the official API.
        params = [(name, value) for name, value in parse_qsl(query, max_num_fields=40)
                  if name not in {"email", "session_id", "guest_session_id", "access_token"}]
        if not any(name == "api_key" and re.fullmatch(r"[a-fA-F0-9]{32}", value) for name, value in params):
            raise ValueError("Missing TMDB key")
        path = "/3/" + endpoint + "?" + urlencode(params)
        if not self.active.acquire(blocking=False):
            raise TimeoutError("TMDB relay busy")
        try:
            return self.cache(("tmdb", path), lambda: self.fetch(path), 180)
        finally:
            self.active.release()

    def fetch(self, path):
        for address in self.resolve()[:3]:
            with closing(TmdbConnection(address, self.context, self.host)) as connection:
                try:
                    connection.connect()
                except OSError:
                    continue
                connection.request("GET", path, headers={"Accept": "application/json"})
                response = connection.getresponse()
                if 400 <= response.status < 500:
                    return response.status, {}
                if response.status != 200:
                    raise OSError("TMDB upstream unavailable")
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise ValueError("TMDB response too large")
                return 200, json.loads(raw)
        raise OSError("TMDB connection unavailable")


    def get_image(self, endpoint):
        if not self.active.acquire(blocking=False):
            raise TimeoutError("TMDB image relay busy")
        try:
            for address in self.resolve()[:3]:
                with closing(TmdbConnection(address, self.context, self.host)) as connection:
                    try:
                        connection.request("GET", "/" + endpoint, headers={"Accept": "*/*"})
                        response = connection.getresponse()
                        if response.status in (404, 410):
                            return response.status, "text/plain", b""
                        mime = response.headers.get_content_type()
                        if response.status != 200 or mime not in {
                            "image/jpeg", "image/png", "image/webp", "image/avif", "image/gif", "image/svg+xml"
                        }:
                            continue
                        body = response.read(MAX_IMAGE_RESPONSE + 1)
                        if body and len(body) <= MAX_IMAGE_RESPONSE:
                            return 200, mime, body
                    except (OSError, http.client.HTTPException):
                        continue
            raise OSError("TMDB image upstream unavailable")
        finally:
            self.active.release()
