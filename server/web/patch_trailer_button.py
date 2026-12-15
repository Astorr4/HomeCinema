"""Move Lampa's native trailer action into the main title controls."""

import json
import re


TEMPLATE = re.compile(r'^  var html(?:\$\w+)? = (".*");$', re.MULTILINE)
WATCH_BUTTON = """                <div class="full-start__button selector button--play">
                    <svg><use xlink:href="#sprite-play"></use></svg>

                    <span>#{title_watch}</span>
                </div>"""
TRAILER_BUTTON = """        <div class="full-start__button selector view--trailer">
            <svg><use xlink:href="#sprite-trailer"></use></svg>

            <span>#{full_trailers}</span>
        </div>"""
MAIN_TRAILER_BUTTON = """                <div class="full-start__button selector view--trailer" role="button" aria-label="#{full_trailers}">
                    <svg><use xlink:href="#sprite-trailer"></use></svg>

                    <span>#{full_trailers}</span>
                </div>"""
ICON_ONLY_TRAILER_BUTTON = """                <div class="full-start__button selector view--trailer" role="button" aria-label="#{full_trailers}" title="#{full_trailers}">
                    <svg><use xlink:href="#sprite-trailer"></use></svg>
                </div>"""


def patch(source):
    matches = [
        match for match in TEMPLATE.finditer(source)
        if "full-start-new__buttons" in match[1] and "view--trailer" in match[1]
    ]
    if len(matches) != 1:
        raise ValueError("Expected one Lampa detail template with a trailer action")
    match = matches[0]
    html = json.loads(match[1])
    if html.count(WATCH_BUTTON) != 1 or html.count("view--trailer") != 1:
        raise ValueError("Expected one Watch button and one trailer action in the detail template")
    main_action = WATCH_BUTTON + "\n\n" + MAIN_TRAILER_BUTTON
    old_main_action = WATCH_BUTTON + "\n\n" + ICON_ONLY_TRAILER_BUTTON
    if main_action in html:
        return source
    if old_main_action in html:
        html = html.replace(old_main_action, main_action, 1)
    elif "\n\n" + TRAILER_BUTTON in html:
        html = html.replace("\n\n" + TRAILER_BUTTON, "", 1)
        html = html.replace(WATCH_BUTTON, main_action, 1)
    else:
        raise ValueError("Expected the trailer action in a known location")
    return source[:match.start(1)] + json.dumps(html) + source[match.end(1):]
