"""Prepare a fresh Lampa static tree for a HomeCinema server."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from patch_chapter_skip import patch_introdb
from patch_watch_progress import patch as patch_watch_progress
import patch_library
import patch_voice_search


WEB = Path(__file__).resolve().parent
ANDROID_BRIDGE = WEB.parents[1] / "android-tv" / "web" / "homecinema-android.js"
PROJECT = WEB.parents[1]
ASSETS = (
    "homecinema-device.css",
    "homecinema-download.js",
    "homecinema-download.css",
    "homecinema-watch-progress.css",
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
    mobile_search = r'<div class=\"navigation-bar__item\" data-action=\"search\">'
    mobile_catalog = """<div class="navigation-bar__item" data-action="catalog">
            <div class="navigation-bar__icon">
                <svg><use xlink:href="#sprite-catalog"></use></svg>
            </div>
            <div class="navigation-bar__label">#{menu_catalog}</div>
        </div>

        """
    replacements = (
        (mobile_search, json.dumps(mobile_catalog)[1:-1] + mobile_search),
        (
            """        } else if (action == 'search') {
          Lampa.Search.open();""",
            """        } else if (action == 'catalog') {
          catalog();
        } else if (action == 'search') {
          Lampa.Search.open();""",
        ),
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
            """      link: Torserver.url() === location.origin + '/torrserver' && window.homecinemaTorrentLink
        ? window.homecinemaTorrentLink(SERVER.object.MagnetUri || SERVER.object.Link)
        : SERVER.object.MagnetUri || SERVER.object.Link,""",
        ),
        (
            "  function api$2(url) {\n    var base = Utils$1.protocol() + 'api.themoviedb.org/3/' + url;",
            """  function api$2(url) {
    if (Storage.field('proxy_tmdb') && proxy('tmdb_proxy_api') === location.origin + '/tmdb-api') {
      return location.origin + '/homecinema-tmdb/' + url;
    }
    var base = Utils$1.protocol() + 'api.themoviedb.org/3/' + url;""",
        ),
        (
            "  function image(url) {\n    var base = Utils$1.protocol() + 'image.tmdb.org/' + url;",
            """  function image(url) {
    if (Storage.field('proxy_tmdb') && proxy('tmdb_proxy_image') === location.origin + '/tmdb-image' &&
        typeof url === 'string' && url.indexOf('t/p/') === 0) {
      return location.origin + '/homecinema-posters/' + url.slice(4);
    }
    var base = Utils$1.protocol() + 'image.tmdb.org/' + url;""",
        ),
    )
    for original, replacement in replacements:
        if app.count(original) != 1:
            raise ValueError(f"Expected one public client integration point: {original}")
        app = app.replace(original, replacement, 1)
    return app


def replace_about(app):
    template = (WEB / "homecinema-about.html").read_text(encoding="utf-8").strip()
    app, count = re.subn(
        r'(?m)^  var html\$1H = "<div class=\\"about\\">[^\n]*";$',
        lambda _: f"  var html$1H = {json.dumps(template, ensure_ascii=False)};",
        app,
    )
    if count != 1:
        raise ValueError("Expected one Lampa information panel template")
    old = """        if (window.lampa_settings.white_use) {
          about.find('.about__contacts > div:eq(1)').remove();
        }

        if (Platform.is('android')) {
          about.find('.platform_android').removeClass('hide');
          about.find('.version_android').text(Platform.version('android'));
        }"""
    new = r"""        var nativeBuild = /\bhomecinema_app\/(\d+)/.exec(navigator.userAgent);
        if (nativeBuild && window.homecinemaNative) {
          about.find('.platform_android').removeClass('hide');
          var androidVersion = about.find('.version_android');
          androidVersion.text('Сборка ' + nativeBuild[1]);
          fetch('/homecinema-updates/latest.json').then(function (response) {
            return response.ok ? response.json() : null;
          }).then(function (release) {
            if (release && String(release.versionCode) === nativeBuild[1] &&
                typeof release.versionName === 'string') {
              androidVersion.text(release.versionName);
            }
          }).catch(function () {});
        }

        about.find('a.selector').on('click hover:enter', function (event) {
          event.preventDefault();
          if (this.origin === location.origin) {
            location.assign(this.href);
          } else if (window.homecinemaNative && window.HomeCinemaNative) {
            window.HomeCinemaNative.postMessage(JSON.stringify({action: 'open', url: this.href}));
          } else {
            window.open(this.href, '_blank', 'noopener,noreferrer');
          }
        });"""
    if app.count(old) != 1:
        raise ValueError("Expected one Lampa information panel handler")
    return app.replace(old, new, 1)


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
    revision_id, modified_date = subprocess.check_output(
        ["git", "-C", str(PROJECT), "log", "-1", "--format=%H%n%cs"], text=True
    ).splitlines()
    project_source = "https://github.com/Astorr4/HomeCinema/tree/" + revision_id
    change_notice = f"Modified by HomeCinema on {modified_date}. GNU GPL v2. See /homecinema-licenses/."
    with tempfile.TemporaryDirectory(prefix=".homecinema-", dir=output.parent) as temp:
        stage = Path(temp) / "site"
        shutil.copytree(source, stage, symlinks=True, ignore=shutil.ignore_patterns(".git", ".github", ".env*", "node_modules"))
        for path in stage.rglob("*"):
            if path.is_symlink():
                raise ValueError(f"Symbolic links are not supported in a Lampa release tree: {path.name}")
        subprocess.run(["git", "apply", "--whitespace=nowarn", str(WEB / "working-lampa.patch")],
                       cwd=stage, check=True)
        app = replace_about(preserve_public_client((stage / "app.min.js").read_text(encoding="utf-8")))
        app = patch_watch_progress(patch_introdb(app))
        for asset in ("homecinema-browser-audio.js", "homecinema-rating.js"):
            app, count = re.subn(re.escape(asset) + r"(?:\?v=[0-9a-f]{20})?(?=['\"])",
                                 f"{asset}?v={version[asset]}", app)
            if count != 1:
                raise ValueError(f"Expected one revision of {asset}")
        app_data = (f"/* {change_notice} */\n" + app).encode("utf-8")
        version["app.min.js"] = revision(app_data)
        index = patch_library.patch_index(index, version)
        tags = [
            f'<script src="/{name}?v={version[name]}"></script>'
            for name in ("homecinema-android.js", "homecinema-startup.js", "homecinema-download.js")
        ]
        for asset in ("homecinema-device.css", "homecinema-download.css", "homecinema-watch-progress.css"):
            tags.append(f'<link rel="stylesheet" href="/{asset}?v={version[asset]}">')
        index = index.replace("</head>", "    " + "\n    ".join(tags) + "\n</head>", 1)
        for name, data in assets.items():
            (stage / name).write_bytes(data)
        (stage / "app.min.js").write_bytes(app_data)
        (stage / "index.html").write_text(f"<!-- {change_notice} -->\n" + index, encoding="utf-8", newline="\n")
        licenses = stage / "homecinema-licenses"
        licenses.mkdir()
        license_page = (WEB / "homecinema-licenses.html").read_text(encoding="utf-8")
        (licenses / "index.html").write_text(license_page.replace("@HOMECINEMA_SOURCE@", project_source),
                                            encoding="utf-8", newline="\n")
        for name in ("Lampa-GPL-2.0.txt", "Jellyfin-Media3-GPL-3.0.txt"):
            shutil.copyfile(PROJECT / "third-party" / name, licenses / name)
        shutil.copyfile(PROJECT / "THIRD-PARTY.md", licenses / "THIRD-PARTY.txt")
        shutil.copyfile(WEB / "browser-audio" / "THIRD-PARTY.txt", licenses / "BROWSER-AUDIO.txt")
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
