"""Look up ratings without exposing the PoiskKino credential to browsers."""

from functools import lru_cache
from http.client import HTTPSConnection
import json
import os
import re
from time import monotonic
from urllib.parse import parse_qs, urlencode

PATH = "/homecinema-ratings"


def ratings(query):
    fields = parse_qs(query, max_num_fields=3)
    if any(len(values) != 1 for values in fields.values()):
        raise ValueError("Repeated rating field")
    if set(fields) == {"imdb"} and re.fullmatch(r"tt[0-9]{5,12}", fields["imdb"][0]):
        field, value, kind = "imdb", fields["imdb"][0], ""
    elif (set(fields) == {"tmdb", "kind"} and re.fullmatch(r"[1-9][0-9]{0,9}", fields["tmdb"][0])
          and fields["kind"][0] in {"movie", "tv"}):
        field, value, kind = "tmdb", fields["tmdb"][0], fields["kind"][0]
    else:
        raise ValueError("Rating lookup requires a valid IMDb or TMDB ID")
    if not os.environ.get("POISKKINO_API_KEY"):
        return {}
    return fetch_ratings(field, value, kind, int(monotonic()) // 21600)


@lru_cache(maxsize=2048)
def fetch_ratings(field, value, kind, _window):
    params = [("limit", 5), ("externalId." + field, value),
              ("selectFields", "externalId"), ("selectFields", "rating"), ("selectFields", "isSeries")]
    connection = HTTPSConnection("api.poiskkino.dev", timeout=5)
    try:
        connection.request("GET", "/v1.4/movie?" + urlencode(params),
                           headers={"X-API-KEY": os.environ["POISKKINO_API_KEY"], "Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise OSError("PoiskKino returned HTTP " + str(response.status))
        payload = json.loads(response.read(65536))
    finally:
        connection.close()

    for row in payload.get("docs", []):
        if str((row.get("externalId") or {}).get(field, "")) != value:
            continue
        if kind and row.get("isSeries") is not (kind == "tv"):
            continue
        found = row.get("rating") or {}
        return {key: found[key] for key in ("kp", "imdb")
                if type(found.get(key)) in (int, float) and 0 < found[key] <= 10}
    return {}
