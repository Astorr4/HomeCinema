"""Use the TorrServer health endpoint for the local settings indicator."""


def patch(source):
    original = """      torrent_net["native"](Utils$1.checkEmptyUrl(Storage.get(name)), function () {"""
    replacement = """      var checkUrl = Utils$1.checkEmptyUrl(url);
      if (checkUrl === window.location.origin + '/torrserver') checkUrl += '/echo';

      torrent_net["native"](checkUrl, function () {"""
    if source.count(original) != 1:
        raise ValueError("Expected one TorrServer settings connection check")
    return source.replace(original, replacement, 1)
