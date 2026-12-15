"""Render the signed installation links for the authenticated HomeCinema page."""

import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote


ROOT = Path(__file__).resolve().parent


def main():
    settings = dict(
        line.split("=", 1) for line in (ROOT / ".env").read_text().splitlines() if "=" in line
    )
    base = settings["BASE_URL"]
    profile = json.loads((ROOT / "profile.json").read_text())
    uuid = profile["uuid"]
    token = profile["encryptedPassword"]
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+", base):
        raise ValueError("Invalid public URL")
    if not re.fullmatch(r"[a-f0-9-]{36}", uuid) or not re.fullmatch(r"[A-Za-z0-9._~=-]+", token):
        raise ValueError("Invalid profile path")
    identity = f"{uuid}/{token}"
    manifest = f"{base}/stremio/{identity}/manifest.json"
    links = {
        "manifest": manifest,
        "stremio": manifest.replace("https://", "stremio://", 1),
        "browser": f"https://web.stremio.com/#/addons?addon={quote(manifest, safe='')}",
        "catalog": f"/jellyfin/{identity}/web/",
    }
    template = Path(sys.argv[1]).read_text()
    rendered = re.sub(r"{{([a-z]+)}}", lambda match: html.escape(links[match[1]]), template)
    sys.stdout.write(rendered)


if __name__ == "__main__":
    main()
