"""Add IntroDB lookup parameters and attribution to the Lampa skip control."""


def patch_introdb(source):
    replacements = (
        (
            """    chapterRequest.timeout(22000);
    chapterRequest.silent('/homecinema-chapters?hash=' + match[1] + '&index=' + index, function (result) {""",
            """    var query = new URLSearchParams({ hash: match[1], index: index });
    var card = data.card || {};
    var imdb = card.imdb_id || (card.external_ids || {}).imdb_id;
    if (/^tt[0-9]{7,10}$/.test(imdb || '') && /^[1-9][0-9]{0,3}$/.test(String(data.season)) &&
        /^[1-9][0-9]{0,3}$/.test(String(data.episode))) {
      query.set('imdb_id', imdb);
      query.set('season', data.season);
      query.set('episode', data.episode);
    }
    chapterRequest.timeout(22000);
    chapterRequest.silent('/homecinema-chapters?' + query.toString(), function (result) {""",
        ),
        (
            "    skip_text_btn = Lang.translate('player_segments_skip_now');",
            """    skip_text_btn = Lang.translate('player_segments_skip_now') + (e.segment.estimated ? ' \u00b7 IntroDB' : '');""",
        ),
    )
    for old, new in replacements:
        if source.count(old) != 1:
            raise ValueError(f"Expected one IntroDB integration point: {old[:80]}")
        source = source.replace(old, new, 1)
    return source
