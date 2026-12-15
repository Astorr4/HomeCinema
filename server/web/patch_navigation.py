"""Trim the HomeCinema sidebar and remove the torrent audio-mode selector."""

import re


def patch_sidebar(source):
    """Keep these categories in the catalogue instead of the sidebar."""
    start = source.index("  var menu_items = [")
    stop = source.index("\n  }];", start)
    menu = source[start:stop]
    for action, title in (("movie", "menu_movies"), ("tv", "menu_tv"),
                          ("cartoon", "menu_multmovie"), ("anime", "menu_anime")):
        entry = f"""  }}, {{
    action: '{action}',
    title: '{title}',
    sprite: '{action}'
"""
        menu = menu.replace(entry, "")
        if f"action: '{action}'" in menu:
            raise ValueError(f"Unexpected sidebar item format for {action}")
    return source[:start] + menu + source[stop:]


def patch(source):
    def replace(old, new=""):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one navigation integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    for action, title in (("filter", "menu_filter"), ("feed", "menu_feed")):
        replace(f"""  }}, {{
    action: '{action}',
    title: '{title}',
    sprite: '{action}'
""")
    replace("      if (!window.lampa_settings.feed && item.action == 'feed') return false;\n")
    replace(" || item.action == 'feed'")
    replace("""      if (prepared(action, ['feed'])) {
        router.call('feed', {
          title: Lang.translate('menu_feed')
        });
      }

""")
    replace("      if (action == 'filter') Filter$1.show();\n")
    start = source.index('  /**\n   * Компонент "Лента"')
    stop = source.index('  /**\n   * Компонент "Избранное"', start)
    replace(source[start:stop])
    replace("    feed: Feed,\n")
    replace("    // Показать ленту\n    feed: true,\n")
    for template, symbol in (("feed_item", "html$G"), ("feed_head", "html$F"), ("feed_episode", "html$E")):
        replace(f"    {template}: {symbol},\n")
        source, changes = re.subn(r"^  var " + re.escape(symbol) + r" = [^\n]*\n\n", "",
                                 source, flags=re.MULTILINE)
        if changes != 1:
            raise ValueError(f"Expected one template definition for {template}")
    for key in ("menu_feed", "lampa_movie_title", "lampa_movie_descr"):
        source, changes = re.subn(r"^    " + key + r": [^\n]*\n", "", source, flags=re.MULTILINE)
        if changes != 1:
            raise ValueError(f"Expected one translation for {key}")
    replace("'catalog', 'feed', 'filter', 'relise'", "'catalog', 'relise'")
    replace(", .head .open--feed")

    start = source.index("    var audioBar;")
    stop = source.index("    function decorateRelease(element) {", start)
    replace(source[start:stop], "\n")
    replace("      audioBar = $('<div class=\"hc-audio-mode hide\"></div>');\n")
    replace("""        unifiedSearch = !!data.homecinema_sources;
        originalLanguage = data.homecinema_original || '';
        if (audioMode === 'original' && !originalLanguage) audioMode = 'preferred';
""")
    replace("          drawAudioMode(_this2);\n")
    replace("      files.appendHead(audioBar);\n")
    replace("        rankRussian();\n")
    replace("      if (need === 'popular') rankRussian();\n")
    replace("""        if (unifiedSearch) {
          var audio = element.homecinema_audio;
          if (audioMode === 'preferred' && (audio === 'original' || audio === 'other')) return false;
          if (audioMode === 'russian' && audio !== 'russian') return false;
          if (audioMode === 'original' && (element.languages || []).indexOf(originalLanguage) < 0) return false;
        }
""")
    return patch_sidebar(source)
