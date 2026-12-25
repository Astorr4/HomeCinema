"""Shared deployment settings for the HomeCinema HTTP services."""

import os
from pathlib import Path
import re
from urllib.parse import urlsplit


def configured_origin(name):
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    if not re.fullmatch(r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::443)?/?", value):
        raise ValueError(f"{name} must be an HTTPS origin on port 443")
    return "https://" + urlsplit(value).hostname.lower()


_configured_origin = configured_origin("HOMECINEMA_ORIGIN")
ORIGIN = _configured_origin or "https://cinema.example.test"
PUBLIC_ORIGIN = configured_origin("HOMECINEMA_PUBLIC_ORIGIN")
SITE_HOST = urlsplit(ORIGIN).hostname
JACKETT = os.environ.get("JACKETT_URL", "http://127.0.0.1:9117").rstrip("/")


def request_origin(headers):
    # The local NGINX sets this header from the requested host. Only configured origins are trusted.
    host = headers.get("X-HomeCinema-Host")
    if not host:
        return ORIGIN
    origin = "https://" + host.lower()
    return origin if origin in {ORIGIN, PUBLIC_ORIGIN} else None


def require_origin():
    if not _configured_origin:
        raise SystemExit("Set HOMECINEMA_ORIGIN to your server's HTTPS address")


def optional_credential(name):
    directory = os.environ.get("CREDENTIALS_DIRECTORY")
    if not directory:
        return None
    try:
        return (Path(directory) / name).read_text().strip()
    except FileNotFoundError:
        return None
