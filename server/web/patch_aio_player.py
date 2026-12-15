"""Use the Lampa timeline and audio menu with AIOStreams' seekable stream."""


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one player integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    replace(
        "    if (checkVersion(28)) AndroidJS.updateChannel(where);",
        "    if (!window.homecinemaNative && checkVersion(28)) AndroidJS.updateChannel(where);",
    )
    replace(
        """      Preroll.show(data, function () {
        listener$7.send('start', data);
        console.log('Player', 'play url', data.url);
        PlayerVideo.url(Torserver.toPlayUrl(data.url));
        toggle$5();
        Timeline.needToContinue(toggle$5);
        listener$7.send('ready', data);
      });""",
        """      function startPlayback() {
        listener$7.send('start', data);
        console.log('Player', 'play url', data.url);
        PlayerVideo.render().toggleClass('hc-unified-video', Boolean(data.homecinemaPlayback));
        PlayerVideo.url(Torserver.toPlayUrl(data.url));
        toggle$5();
        Timeline.needToContinue(toggle$5);
        listener$7.send('ready', data);
      }

      if (data.homecinemaPlayback) startPlayback();
      else Preroll.show(data, startPlayback);""",
    )
    replace(
        "  function load$4(src) {",
        """  function aioPlayback() {
    var data = Player.playdata();
    return data && data.homecinemaPlayback;
  }

  function videoDuration() {
    var playback = aioPlayback();
    var duration = (playback && playback.duration) || (_video && _video.duration);
    return Number.isFinite(duration) ? duration : 0;
  }

  function videoPosition() {
    var playback = aioPlayback();
    return (_video && _video.currentTime || 0) + (playback ? playback.offset : 0);
  }

  function seekAio(seconds, audio, resume) {
    var playback = aioPlayback();
    var target = Math.max(0, Math.min(Number(seconds) || 0, Math.max(0, videoDuration() - 0.1)));
    var local = target - playback.offset;
    if (audio === playback.selected) {
      for (var index = 0; index < _video.buffered.length; index++) {
        if (local >= _video.buffered.start(index) && local < _video.buffered.end(index)) {
          _video.currentTime = local;
          if (resume) play$4();
          return;
        }
      }
    }
    playback.offset = target;
    playback.selected = audio;
    var data = Player.playdata();
    data.url = playback.url(target, audio);
    loader(true);
    load$4(data.url, resume);
  }

  function recoverAio(error) {
    var playback = aioPlayback();
    if (!playback || playback.mode !== 'copy' || (error.code !== 3 && error.code !== 4)) return false;
    var position = videoPosition();
    playback.mode = 'compatible';
    playback.offset = position;
    var data = Player.playdata();
    data.url = playback.url(position, playback.selected);
    Noty.show('Режим совместимости · до 720p');
    loader(true);
    load$4(data.url, true);
    return true;
  }

  function load$4(src, resume) {""",
    )
    replace(
        "    _video.addEventListener('canplay', function () {\n      listener$9.send('canplay', {});",
        "    _video.addEventListener('canplay', function () {\n      if (aioPlayback()) loader(false);\n      listener$9.send('canplay', {});",
    )
    replace(
        """      if (msg.indexOf('EMPTY SRC') == -1) {
        if (error.code == 3) {""",
        """      if (msg.indexOf('EMPTY SRC') == -1) {
        if (recoverAio(error)) return;
        if (aioPlayback() && error.code >= 2 && error.code <= 4) {
          loader(false);
          listener$9.send('error', {
            error: 'Видео недоступно. Попробуйте открыть эту или другую раздачу.',
            fatal: true
          });
          return;
        }
        if (error.code == 3) {""",
    )
    replace(
        "    console.log('Player', 'video load url:', src);\n\n    _video.load();\n\n    play$4();",
        "    console.log('Player', 'video load url:', src);\n\n    _video.load();\n\n    if (resume !== false) play$4();",
    )
    for event in ("timeupdate", "loadeddata"):
        replace(
            f"listener$9.send('{event}', {{\n        duration: _video.duration,\n        current: _video.currentTime",
            f"listener$9.send('{event}', {{\n        duration: videoDuration(),\n        current: videoPosition()",
        )
    replace(
        "        var duration = _video.duration;",
        """        var duration = videoDuration();
        var playback = aioPlayback();
        var offset = playback ? playback.offset : 0;""",
    )
    replace("_video.buffered.end(_video.buffered.length - 1 - i) / duration",
            "(_video.buffered.end(_video.buffered.length - 1 - i) + offset) / duration")
    replace(
        """      _video.currentTime = rewind_position;
      rewind_position = 0;
      rewind_force = 0;
      play$4();""",
        """      var playback = aioPlayback();
      var position = rewind_position;
      rewind_position = 0;
      rewind_force = 0;
      if (playback) seekAio(position, playback.selected, true);
      else {
        _video.currentTime = position;
        play$4();
      }""",
    )
    replace(
        """    if (!_video.duration) return;
    rewind_position = Math.max(0, Math.min(position_time, _video.duration));
    pause();
    if (rewind_position == 0) _video.currentTime = 0;else if (rewind_position == _video.duration) _video.currentTime = _video.duration;""",
        """    var duration = videoDuration();
    if (!duration) return;
    rewind_position = Math.max(0, Math.min(position_time, duration));
    pause();
    if (!aioPlayback()) {
      if (rewind_position == 0) _video.currentTime = 0;
      else if (rewind_position == duration) _video.currentTime = duration;
    }""",
    )
    replace("      duration: _video.duration,\n      current: rewind_position",
            "      duration: duration,\n      current: rewind_position")
    replace("  function rewind(forward, custom_step) {\n    if (_video.duration) {",
            "  function rewind(forward, custom_step) {\n    if (videoDuration()) {")
    replace("        rewind_position = _video.currentTime;", "        rewind_position = videoPosition();")
    replace("var skip = Segments$1.get(_video.currentTime);", "var skip = Segments$1.get(videoPosition());")
    replace("Math.min(_video.duration, skip.segment.end)", "Math.min(videoDuration(), skip.segment.end)")
    replace(
        "  function to(seconds) {\n    pause();",
        """  function to(seconds) {
    var playback = aioPlayback();
    if (playback) return seekAio(seconds === -1 ? videoDuration() - 3 : seconds, playback.selected, true);
    pause();""",
    )
    replace(
        """      var vid = PlayerVideo.video();

      if (vid && vid.duration) {
        if (!Platform.screen('mobile')) e.time.removeClass('hide').text(Utils$1.secondsToTime(vid.duration * e.percent)).css('left', e.percent * 100 + '%');

        if (e.method == 'click') {
          PlayerVideo.to(vid.duration * e.percent);
        }
      }""",
        """      var duration = videoDuration();
      if (duration) {
        if (!Platform.screen('mobile')) e.time.removeClass('hide').text(Utils$1.secondsToTime(duration * e.percent)).css('left', e.percent * 100 + '%');
        if (e.method == 'click') PlayerVideo.to(duration * e.percent);
      }""",
    )
    replace("(PlayerVideo.video().duration || 0)", "videoDuration()")
    replace(
        """    if (PlayerPanel.visibleStatus() && video && video.duration) {
      elems.timeend.text(Lang.translate('player_time_end') + ' ' + Utils$1.parseTime(new Date(Date.now() + (video.duration - video.currentTime) * 1000)).time);""",
        """    if (PlayerPanel.visibleStatus() && video && videoDuration()) {
      var remaining = Math.max(0, videoDuration() - videoPosition());
      elems.timeend.text(Lang.translate('player_time_end') + ' ' + Utils$1.parseTime(new Date(Date.now() + remaining * 1000)).time);""",
    )
    return source
