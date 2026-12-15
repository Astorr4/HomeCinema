"""Create a private AIOStreams configuration through its local HTTP API."""

import argparse
import base64
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
BASE = "http://127.0.0.1:19093"
CATALOGS = ("cinemeta", "anime-kitsu")
BUILTINS = ("knaben", "therarbg", "eztv", "animetosho", "seadex")
PUBLIC_ADDONS = ("comet", "torrentio")
BUILTIN_TIMEOUT = 7500
PUBLIC_TIMEOUT = 11000
SEARCH_FILTERS = {"requiredLanguages": [], "excludedQualities": []}


def request(path, data=None, headers=None, method=None):
    headers = {"Accept": "application/json", **(headers or {})}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    try:
        with urlopen(Request(BASE + path, body, headers, method=method), timeout=70) as response:
            return json.load(response), response.headers
    except HTTPError as error:
        result = json.load(error)
        details = result.get("error")
        if isinstance(details, dict):
            details = details.get("message") or details.get("detail") or details.get("code")
        route = path if path.startswith("/api/v1/") else "Stremio manifest"
        raise SystemExit(f"{route} HTTP {error.code}: {result.get('detail') or details}")


def main(search_backup=None, broaden_search=False):
    settings = dict(
        line.split("=", 1) for line in (ROOT / ".env").read_text().splitlines() if "=" in line
    )
    public = settings["BASE_URL"]
    accounts = dict(pair.split(":", 1) for pair in settings["AIOSTREAMS_AUTH"].split(","))
    _, headers = request(
        "/api/v1/auth/login",
        {"username": "admin", "password": accounts["admin"]},
        {"Origin": public},
    )
    session = headers["Set-Cookie"].split(";", 1)[0]
    headers = {"Cookie": session, "Origin": public}
    status, _ = request("/api/v1/status", headers=headers)
    definitions = {preset["ID"]: preset for preset in status["data"]["settings"]["presets"]}

    def preset(source, overrides):
        options = {
            entry["id"]: entry["default"] for entry in definitions[source]["OPTIONS"]
            if entry.get("default") is not None
        }
        return {"type": source, "instanceId": source, "enabled": True,
                "options": {**options, **overrides}}

    profile_path = ROOT / "profile.json"
    os.umask(0o077)
    if search_backup or broaden_search:
        profile = json.loads(profile_path.read_text())
        basic = base64.b64encode(f"{profile['uuid']}:{profile['password']}".encode()).decode()
        auth = {**headers, "Authorization": f"Basic {basic}"}
        response, _ = request("/api/v1/user?raw=true", headers=auth)
        config = response["data"]["userData"]
        if broaden_search and all(config.get(key) == value for key, value in SEARCH_FILTERS.items()):
            print("AIOStreams search filters are already broadened")
            return
        if search_backup:
            saved = json.loads(search_backup.read_text())
            if saved.get("uuid") != profile["uuid"]:
                raise SystemExit("The backup belongs to a different profile")
        backup = ROOT / ("profile-config-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".json")
        with backup.open("x") as output:
            json.dump(config, output)
        if broaden_search:
            config.update(SEARCH_FILTERS)
            request("/api/v1/user", {"config": config}, auth, "PUT")
            response, _ = request("/api/v1/user?raw=true", headers=auth)
            active = response["data"]["userData"]
            if any(active.get(key) != value for key, value in SEARCH_FILTERS.items()):
                raise SystemExit(f"AIOStreams did not apply the search filters. Backup: {backup.name}")
            print(f"Broadened AIOStreams search; previous profile saved to {backup.name}")
            return
        for key in ("presets", "serviceWrap", "requiredLanguages", "preferredLanguages", "preferredResolutions",
                    "excludedQualities", "sortCriteria", "deduplicator", "seasonEpisodeMatching", "languageInference"):
            config[key] = saved[key]
        managed = {"homecinema-verify-audio", "homecinema-verify-movie-audio"}
        if config.get("variants"):
            config["variants"] = [entry for entry in config["variants"] if entry["id"] not in managed]
        request("/api/v1/user", {"config": config}, auth, "PUT")
        response, _ = request("/api/v1/user?raw=true", headers=auth)
        active = response["data"]["userData"]
        if active["presets"] != saved["presets"] or any(entry["id"] in managed for entry in active.get("variants", [])):
            raise SystemExit("The restored AIOStreams search did not match the backup")
        print(f"Restored {len(active['presets'])} AIOStreams presets; previous profile saved to {backup.name}")
        return

    config = {
        "addonName": "HomeCinema",
        "services": [{
            "id": "aiostreams", "enabled": True,
            "credentials": {"aiostreamsAuth": "engine:" + accounts["engine"]},
        }],
        "presets": [
            preset(source, options)
            for source, options in [
                *((source, {}) for source in CATALOGS),
                *((source, {"timeout": BUILTIN_TIMEOUT}) for source in BUILTINS),
                ("comet", {"timeout": PUBLIC_TIMEOUT, "includeP2P": True}),
                ("torrentio", {"timeout": PUBLIC_TIMEOUT}),
            ]
        ],
        "serviceWrap": {"enabled": True, "presets": list(PUBLIC_ADDONS), "services": ["aiostreams"]},
        "formatter": {"id": "prism"},
        **SEARCH_FILTERS,
        "preferredLanguages": ["Russian", "Original"],
        "preferredResolutions": [
            "2160p", "1440p", "1080p", "720p", "576p", "480p", "360p", "240p", "144p", "Unknown",
        ],
        "sortCriteria": {"global": [
            {"key": key, "direction": "desc"} for key in ("resolution", "language", "seeders")
        ]},
        "deduplicator": {
            "enabled": True, "keys": ["infoHash", "filename"], "multiGroupBehaviour": "conservative",
            "cached": "per_addon", "uncached": "per_addon", "p2p": "per_addon",
        },
        "seasonEpisodeMatching": {"enabled": True, "strict": False},
        "languageInference": {"enabled": False},
    }
    payload = {"config": config}
    if profile_path.exists():
        profile = json.loads(profile_path.read_text())
        basic = base64.b64encode(f"{profile['uuid']}:{profile['password']}".encode()).decode()
        request("/api/v1/user", payload, {**headers, "Authorization": f"Basic {basic}"}, "PUT")
    else:
        password = secrets.token_urlsafe(27)
        result, _ = request("/api/v1/user", {**payload, "password": password}, headers)
        profile = {**result["data"], "password": password}
        profile_path.write_text(json.dumps(profile))
    for key in ("uuid", "encryptedPassword"):
        if not re.fullmatch(r"[a-zA-Z0-9._~=-]+", profile[key]):
            raise ValueError(f"Unexpected {key} format")
    endpoint = f"/stremio/{profile['uuid']}/{profile['encryptedPassword']}/manifest.json"
    manifest, _ = request(endpoint)
    print("Configured", manifest["name"], "with", len(manifest.get("catalogs", [])), "catalogs")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--restore-search", type=Path, help="Restore search settings from a profile backup")
    modes.add_argument("--broaden-search", action="store_true", help="Broaden filters for the existing profile")
    args = cli.parse_args()
    main(args.restore_search, args.broaden_search)
