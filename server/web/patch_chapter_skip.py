"""Use the Lampa skip control for named chapters from the current torrent file."""


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one chapter skip integration point: {old[:80]}")
        source = source.replace(old, new, 1)

    replace("""  var skip_preview_lead = 5;

  function init$11() {""", """  var skip_preview_lead = 5;
  var chapterRequest = new Request();
  var chapters = [];

  function loadChapters(data) {
    chapterRequest.clear();
    chapters = [];
    if (!data) return;
    var match = /^([a-f0-9]{40})$/i.exec(data.torrent_hash || '');
    var index = SubsTorserver.fileIndex(data);
    if (!match || index < 0 || !/^[0-9]{1,6}$/.test(String(index)) ||
        String(data.url).indexOf(window.location.origin + '/torrserver/stream/') !== 0) return;
    var video = PlayerVideo.video();
    chapterRequest.timeout(22000);
    chapterRequest.silent('/homecinema-chapters?hash=' + match[1] + '&index=' + index, function (result) {
      if (Player.playdata() !== data || PlayerVideo.video() !== video || !result ||
          !Array.isArray(result.segments)) return;
      chapters = result.segments;
    }, function () {}, false, { dataType: 'json' });
  }

  function init$11() {""")
    replace("""    Player.listener.follow('destroy', destroy$l);
  }""", """    PlayerVideo.listener.follow('loadeddata', function () { loadChapters(Player.playdata()); });
    PlayerVideo.listener.follow('destroy', function () {
      chapterRequest.clear();
      chapters = [];
    });
    Player.listener.follow('destroy', destroy$l);
  }""")
    replace("""    time = parseFloat(time) || 0;
    var skip = scanSkip(time, lead, true);""", """    time = parseFloat(time) || 0;
    var chapter = chapters.find(function (segment) {
      return !segment.skiped && time >= segment.start && time < segment.end;
    });
    if (chapter) return { type: 'chapter', segment: chapter, phase: 'inside' };
    var skip = scanSkip(time, lead, true);""")
    replace("""      var user_seg = near && Storage.get('player_segments_' + near.type, 'auto') == 'user' && !near.segment.skiped;""",
            """      var user_seg = near && !near.segment.skiped &&
        (near.type === 'chapter' || Storage.get('player_segments_' + near.type, 'auto') == 'user');""")
    replace("""    if (end) {
      skip_text_in = Lang.translate('player_segments_next_in');
      skip_text_btn = Lang.translate('player_segments_next');
    } else {
      skip_text_in = Lang.translate('player_segments_skip_in');
      skip_text_btn = Lang.translate('player_segments_skip_now');
    }""", """    skip_text_in = Lang.translate('player_segments_skip_in');
    skip_text_btn = Lang.translate('player_segments_skip_now');""")
    replace("""    skip_button.removeClass('hide');
    if (Controller.enabled().name == 'player') toggle$9();""", """    skip_button.removeClass('hide');
    var controller = Controller.enabled().name;
    if (controller === 'player' || (skip_current.type === 'chapter' && controller === 'player_panel')) toggle$9();""")
    return patch_introdb(source)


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
