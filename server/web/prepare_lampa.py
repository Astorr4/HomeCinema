"""Prepare a fresh Lampa static tree for a HomeCinema server."""

import argparse
import hashlib
from pathlib import Path
import shutil
import tempfile

import patch_android_bridge_startup
import patch_browser_audio
import patch_chapter_skip
import patch_library
import patch_release_download
import patch_torrserver_health
import patch_voice_search


WEB = Path(__file__).resolve().parent
ANDROID_BRIDGE = WEB.parents[1] / "android-tv" / "web" / "homecinema-android.js"
ASSETS = (
    "homecinema-device.css",
    "homecinema-download.js",
    "homecinema-library.css",
    "homecinema-library.js",
    "homecinema-startup.js",
    "homecinema-welcome.css",
    "homecinema-welcome-icon.png",
)


def patch_app(source, audio_revision):
    pairs = (
        (
            "    var base = Utils$1.protocol() + 'api.themoviedb.org/3/' + url;\n"
            "    return Storage.field('proxy_tmdb') && Storage.field('tmdb_proxy_api') ? proxy('tmdb_proxy_api') + '/' + base : base;",
            "    return window.location.origin + '/homecinema-tmdb/' + url.replace(/^\\/+/, '');",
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
    for old, new in pairs:
        if source.count(old) != 1:
            raise ValueError(f"Unsupported Lampa bundle: expected one instance of {old!r}")
        source = source.replace(old, new, 1)

    source = patch_voice_search.patch(source)
    if source.count("if (checkVersion(28)) AndroidJS.updateChannel(where);") != 1:
        raise ValueError("Unsupported Lampa bundle: Android update hook")
    source = source.replace("if (checkVersion(28)) AndroidJS.updateChannel(where);",
                            "if (!window.homecinemaNative && checkVersion(28)) AndroidJS.updateChannel(where);", 1)
    source = patch_android_bridge_startup.patch(source)
    for patch in (patch_release_download, patch_library, patch_torrserver_health, patch_chapter_skip):
        source = patch.patch(source)
    return patch_browser_audio.patch(source, audio_revision)


def revision(data):
    return hashlib.sha256(data).hexdigest()[:20]


def prepare(source, output, audio):
    source = source.resolve()
    output = output.resolve()
    if source == output or source in output.parents or output.exists():
        raise ValueError("Use a new output directory outside the Lampa source")
    app = (source / "app.min.js").read_text(encoding="utf-8")
    index = (source / "index.html").read_text(encoding="utf-8")
    audio_data = audio.read_bytes()
    app_data = patch_app(app, revision(audio_data)).encode("utf-8")

    assets = {name: (WEB / name).read_bytes() for name in ASSETS}
    assets[ANDROID_BRIDGE.name] = ANDROID_BRIDGE.read_bytes()
    assets["homecinema-browser-audio.js"] = audio_data
    version = {name: revision(data) for name, data in assets.items()}
    version["app.min.js"] = revision(app_data)
    index = patch_library.patch_index(index, version)
    tags = [
        f'<script src="/{name}?v={version[name]}"></script>'
        for name in ("homecinema-android.js", "homecinema-startup.js", "homecinema-download.js")
    ]
    tags.append(f'<link rel="stylesheet" href="/homecinema-device.css?v={version["homecinema-device.css"]}">')
    index = index.replace("</head>", "    " + "\n    ".join(tags) + "\n</head>", 1)

    with tempfile.TemporaryDirectory(prefix=".homecinema-", dir=output.parent) as temp:
        stage = Path(temp) / "site"
        shutil.copytree(source, stage, symlinks=True, ignore=shutil.ignore_patterns(".git", ".github", ".env*", "node_modules"))
        for path in stage.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"Symbolic links are not supported in a Lampa release tree: {path.name}")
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
    args = cli.parse_args()
    prepare(args.lampa, args.output, args.audio)
