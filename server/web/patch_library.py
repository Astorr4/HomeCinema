"""Connect the HomeCinema library to the Lampa web shell."""

import re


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
        r"putScript\('/?app\.min\.js\?v=(?:[0-9a-f]{20}'|' \+ cache_version)",
        f"putScript('/app.min.js?v={versions['app.min.js']}'",
        source,
    )
    if changes != 1:
        raise ValueError("Expected one versioned application script")
    old_error = r"\$\('\.no-network'\)\.removeClass\('hide'\)\s+\$\('\.no-network__file'\)\.text\([^\n]+\)"
    new_error = ("document.querySelector('.no-network__file').textContent = src\n"
                 "                            document.querySelector('.no-network').classList.remove('hide')")
    source, changes = re.subn(old_error, new_error, source)
    if changes != 1:
        raise ValueError("Expected one application script error handler")
    return source
