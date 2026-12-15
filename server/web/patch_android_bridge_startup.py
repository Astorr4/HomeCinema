"""Use the Android methods the current HomeCinema WebView actually provides."""


def patch(source):
    replacements = (
        ("typeof AndroidJS.saveBookmarks !== 'undefined'",
         "window.AndroidJS && typeof window.AndroidJS.saveBookmarks === 'function'"),
        ("return AndroidJS.appVersion();",
         "return window.AndroidJS && typeof window.AndroidJS.appVersion === 'function' ? window.AndroidJS.appVersion() : '';"),
        ("if (Platform.is('android')) android_go(params);else go(params);",
         "if (Platform.is('android') && window.AndroidJS && typeof window.AndroidJS.httpReq === 'function'"
         " && typeof window.AndroidJS.getResp === 'function') android_go(params);else go(params);"),
        ("if (checkVersion(15)) AndroidJS.clearDefaultPlayer();",
         "if (window.AndroidJS && typeof window.AndroidJS.clearDefaultPlayer === 'function' && checkVersion(15)) AndroidJS.clearDefaultPlayer();"),
        ("if (!window.homecinemaNative && checkVersion(28)) AndroidJS.updateChannel(where);",
         "if (!window.homecinemaNative && window.AndroidJS && typeof window.AndroidJS.updateChannel === 'function' && checkVersion(28)) AndroidJS.updateChannel(where);"),
    )
    for original, replacement in replacements:
        if source.count(original) != 1:
            raise ValueError(f"Expected one Android compatibility point: {original}")
        source = source.replace(original, replacement, 1)
    return source
