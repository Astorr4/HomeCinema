"""Shared deployment settings for the HomeCinema HTTP services."""

import os
import re
from urllib.parse import urlsplit


_configured_origin = os.environ.get("HOMECINEMA_ORIGIN", "").strip()
if _configured_origin and not re.fullmatch(r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::443)?/?", _configured_origin):
    raise ValueError("HOMECINEMA_ORIGIN must be an HTTPS origin on port 443")
ORIGIN = "https://" + (urlsplit(_configured_origin).hostname or "cinema.example.test").lower()
SITE_HOST = urlsplit(ORIGIN).hostname
JACKETT = os.environ.get("JACKETT_URL", "http://127.0.0.1:9117").rstrip("/")


def require_origin():
    if not _configured_origin:
        raise SystemExit("Set HOMECINEMA_ORIGIN to your server's HTTPS address")
