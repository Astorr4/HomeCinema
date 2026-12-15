"""Place the Translation filter immediately after Quality in torrent results."""


def patch(source):
    original = """      add('quality', Lang.translate('torrent_parser_quality'));
      add('hdr', 'HDR');
      add('dv', 'Dolby Vision');
      add('sub', Lang.translate('torrent_parser_subs'));
      add('voice', Lang.translate('torrent_parser_voice'));"""
    replacement = """      add('quality', Lang.translate('torrent_parser_quality'));
      add('voice', Lang.translate('torrent_parser_voice'));
      add('hdr', 'HDR');
      add('dv', 'Dolby Vision');
      add('sub', Lang.translate('torrent_parser_subs'));"""
    if source.count(original) != 1:
        raise ValueError("Expected one torrent filter menu")
    return source.replace(original, replacement, 1)
