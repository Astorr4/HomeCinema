from contextlib import closing
import http.client
import json
import re
import ssl
import threading
from urllib.parse import parse_qsl, urlencode

HOST = "api.themoviedb.org"
PATH = re.compile(
    r"/homecinema-tmdb/(?P<endpoint>(?:search|discover|movie|tv|person|find|collection|genre|"
    r"trending|configuration|company|network|watch|keyword)(?:/[a-zA-Z0-9_-]+){0,6})"
)
MAX_RESPONSE = 8 * 1024 * 1024


class Tmdb:
    def __init__(self, cache):
        self.cache = cache
        self.context = ssl.create_default_context()
        self.active = threading.BoundedSemaphore(16)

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
        connection = http.client.HTTPSConnection(HOST, timeout=5, context=self.context)
        with closing(connection):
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
