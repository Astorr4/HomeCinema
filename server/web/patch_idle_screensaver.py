"""Turn off the idle screensaver for new and existing HomeCinema profiles."""


def patch(source):
    anchor = "    defaultValue('proxy_tmdb', 'true');\n"
    change = """
    if (!read('homecinema_idle_screensaver_migrated')) {
        storage.setItem('screensaver', 'false');
        storage.setItem('homecinema_idle_screensaver_migrated', 'true');
    }
"""
    if source.count(anchor) != 1 or "homecinema_idle_screensaver_migrated" in source:
        raise ValueError("Expected the unpatched HomeCinema startup configuration")
    return source.replace(anchor, anchor + change, 1)
