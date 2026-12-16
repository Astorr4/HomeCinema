"""Prepare a fresh Lampa static tree for a HomeCinema server."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import patch_library
import patch_voice_search


WEB = Path(__file__).resolve().parent
ANDROID_BRIDGE = WEB.parents[1] / "android-tv" / "web" / "homecinema-android.js"
ASSETS = (
    "homecinema-device.css",
    "homecinema-download.js",
    "homecinema-download.css",
    "homecinema-rating.js",
    "homecinema-library.css",
    "homecinema-library.js",
    "homecinema-startup.js",
    "homecinema-welcome.css",
    "homecinema-welcome-icon.png",
)


def revision(data):
    return hashlib.sha256(data).hexdigest()[:20]


def preserve_public_client(app):
    app = patch_voice_search.patch(app)
    replacements = (
        (
            """    network$d.timeout(5000);
    network$d.silent(url$6() + '/settings', function (json) {""",
            """    network$d.timeout(5000);
    if (url$6() === location.origin + '/torrserver') {
      network$d.silent(url$6() + '/echo', function (version) {
        if (String(version).trim().indexOf('MatriX.') !== 0) {
          fail(Lang.translate('torrent_error_nomatrix'));
          return;
        }
        success();
        gstCheck();
      }, function (a, c) {
        fail(network$d.errorDecode(a, c));
      }, false, { dataType: 'text' });
      return;
    }
    network$d.silent(url$6() + '/settings', function (json) {""",
        ),
        (
            "    if (window.AndroidJS && typeof window.AndroidJS.updateChannel === 'function' && checkVersion(28))",
            "    if (!window.homecinemaNative && window.AndroidJS && typeof window.AndroidJS.updateChannel === 'function' && checkVersion(28))",
        ),
        (
            "      link: SERVER.object.MagnetUri || SERVER.object.Link,",
            "      link: localTorrentLink(SERVER.object.MagnetUri || SERVER.object.Link),",
        ),
        (
            "  function hash() {\n    Torserver.hash({",
            r"""  function localTorrentLink(link) {
    var path = String(link || '').slice(location.origin.length);
    if (link && link.indexOf(location.origin + '/') === 0 &&
        /^\/parser\/catalog\/torrent\/[0-9a-f]{48}$/.test(path) &&
        Torserver.url() === location.origin + '/torrserver') {
      return 'http://127.0.0.1:19091' + path;
    }
    return link;
  }

  function hash() {
    Torserver.hash({""",
        ),
    )
    for original, replacement in replacements:
        if app.count(original) != 1:
            raise ValueError(f"Expected one public client integration point: {original}")
        app = app.replace(original, replacement, 1)
    return app


def prepare(source, output, audio, origin=None, installation_id=None):
    source = source.resolve()
    output = output.resolve()
    if source == output or source in output.parents or output.exists():
        raise ValueError("Use a new output directory outside the Lampa source")
    index = (source / "index.html").read_text(encoding="utf-8")
    audio_data = audio.read_bytes()

    assets = {name: (WEB / name).read_bytes() for name in ASSETS}
    if origin and installation_id:
        profile = json.dumps({"origin": origin, "id": installation_id}, ensure_ascii=True)
        name = "homecinema-startup.js"
        marker = b"null /* installation profile */"
        if assets[name].count(marker) != 1:
            raise ValueError("Expected one HomeCinema installation profile placeholder")
        assets[name] = assets[name].replace(marker, profile.encode("ascii"))
    assets[ANDROID_BRIDGE.name] = ANDROID_BRIDGE.read_bytes()
    assets["homecinema-browser-audio.js"] = audio_data
    version = {name: revision(data) for name, data in assets.items()}
    with tempfile.TemporaryDirectory(prefix=".homecinema-", dir=output.parent) as temp:
        stage = Path(temp) / "site"
        shutil.copytree(source, stage, symlinks=True, ignore=shutil.ignore_patterns(".git", ".github", ".env*", "node_modules"))
        for path in stage.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"Symbolic links are not supported in a Lampa release tree: {path.name}")
        subprocess.run(["git", "apply", "--whitespace=nowarn", str(WEB / "working-lampa.patch")],
                       cwd=stage, check=True)
        app = preserve_public_client((stage / "app.min.js").read_text(encoding="utf-8"))
        for asset in ("homecinema-browser-audio.js", "homecinema-rating.js"):
            app, count = re.subn(re.escape(asset) + r"(?:\?v=[0-9a-f]{20})?(?=['\"])",
                                 f"{asset}?v={version[asset]}", app)
            if count != 1:
                raise ValueError(f"Expected one revision of {asset}")
        app_data = app.encode("utf-8")
        version["app.min.js"] = revision(app_data)
        index = patch_library.patch_index(index, version)
        tags = [
            f'<script src="/{name}?v={version[name]}"></script>'
            for name in ("homecinema-android.js", "homecinema-startup.js", "homecinema-download.js")
        ]
        for asset in ("homecinema-device.css", "homecinema-download.css"):
            tags.append(f'<link rel="stylesheet" href="/{asset}?v={version[asset]}">')
        index = index.replace("</head>", "    " + "\n    ".join(tags) + "\n</head>", 1)
        for name, data in assets.items():
            (stage / name).write_bytes(data)
        (stage / "app.min.js").write_bytes(app_data)
        (stage / "index.html").write_text(index, encoding="utf-8", newline="\n")
        stage.rename(output)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("lampa", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--audio", type=Path, default=WEB / "browser-audio/dist/homecinema-browser-audio.js")
    cli.add_argument("--origin")
    cli.add_argument("--installation-id")
    args = cli.parse_args()
    if bool(args.origin) != bool(args.installation_id):
        cli.error("--origin and --installation-id must be supplied together")
    prepare(args.lampa, args.output, args.audio, args.origin, args.installation_id)
