"""Connect the HomeCinema library to the Lampa web shell."""

import re


HOOK = """  function catalog() {
    Api.menu({"""


def patch(source):
    if source.count(HOOK) != 1:
        raise ValueError("Expected one catalogue menu entry point")
    source = source.replace(HOOK, """  function catalog() {
    if (window.homecinemaLibrary) {
      return window.homecinemaLibrary.open(Lampa, function (card) { router.call('full', card); });
    }
    Api.menu({""", 1)
    init = "    if (window.prepared_app) return;\n    LoadingProgress.init();"
    if source.count(init) != 1:
        raise ValueError("Expected one application preparation entry point")
    return source.replace(init, """    if (window.prepared_app) return;
    if (window.homecinemaLibrary && typeof window.homecinemaLibrary.register === 'function') {
      window.homecinemaLibrary.register(Lampa, function (card) { router.call('full', card); });
    }
    LoadingProgress.init();""", 1)


def patch_index(source, versions):
    if source.count("</head>") != 1:
        raise ValueError("Expected one HTML head closing tag")
    assets = (
        f'    <link rel="stylesheet" href="/homecinema-library.css?v={versions["homecinema-library.css"]}">\n'
        f'    <script src="/homecinema-library.js?v={versions["homecinema-library.js"]}"></script>\n'
    )
    if "homecinema-welcome.css" in versions:
        assets += f'    <link rel="stylesheet" href="/homecinema-welcome.css?v={versions["homecinema-welcome.css"]}">\n'
    source = source.replace("</head>", assets + "</head>", 1)
    source, changes = re.subn(
        r"putScript\('app\.min\.js\?v=(?:[0-9a-f]{20}'|' \+ cache_version)",
        f"putScript('app.min.js?v={versions['app.min.js']}'",
        source,
    )
    if changes != 1:
        raise ValueError("Expected one versioned application script")
    return source
