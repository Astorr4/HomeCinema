"""Separate playback and local downloading on the torrent results screen."""

import argparse
from pathlib import Path


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one torrent action integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    replace(
        """  function start$5(element, movie, downloadOnly) {
    SERVER.object = element;
    SERVER.downloadOnly = !!downloadOnly;
    SERVER.keepForDownload = false;
    if (downloadOnly) callback$1 = false;
    if (movie) SERVER.movie = movie;""",
        """  function start$5(element, movie, downloadOnly, playOnOpen) {
    SERVER = { object: element, movie: movie, downloadOnly: !!downloadOnly, playOnOpen: playOnOpen };
    if (downloadOnly) callback$1 = false;""",
    )
    replace("  var viewed_listener;\n", "")
    replace("  var autostart_timer;\n  var autostart_progress;\n", "")
    replace(
        """  function open$4(hash, movie) {
    SERVER.downloadOnly = false;
    SERVER.keepForDownload = false;
    SERVER.hash = hash;
    if (movie) SERVER.movie = movie;""",
        """  function open$4(hash, movie) {
    SERVER = { hash: hash, movie: movie };""",
    )
    replace(
        "  var formats = ['asf', 'wmv', 'divx', 'avi', 'mp4', 'm4v', 'mov', '3gp', '3g2', 'mkv',",
        "  var formats = ['asf', 'wmv', 'divx', 'avi', 'mp4', 'm4v', 'mov', '3gp', '3g2', 'mkv', 'webm',",
    )
    start = source.index("    var seasons = [];", source.index("  function show$3(files, viewed) {"))
    stop = source.index("\n  function parseSubs(path, files)", start)
    replace(source[start:stop], """    playTorrentFiles(plays, { movie: movie, files: files, viewed: viewed || [] });
  }
""")
    start = source.index("  function showDownloadFiles(hash, files) {")
    stop = source.index("  function list$2(items, params) {", start)
    replace(source[start:stop], """  function showDownloadFiles(hash, files) {
    var downloads = homecinemaDownload();
    var choices = downloads ? files.map(function (file) {
      return { file: file, details: downloads.prepare(hash, file) };
    }).filter(function (choice) { return choice.details; }) : [];

    function close() {
      Modal.close();
      close$5();
    }

    function confirm(choice) {
      var html = $('<div class="torrent-files"></div>');
      var info = $('<div class="torrent-file"></div>');
      info.append($('<div class="torrent-file__title"></div>').text(choice.details.name));
      info.append($('<div class="torrent-file__size"></div>').text(Utils$1.bytesToSize(choice.details.size)));
      html.append(info);
      var actions = $('<div class="hc-download-file-actions"></div>');
      var started = false;
      function start(browserOnly) {
        if (started) return;
        started = true;
        SERVER.keepForDownload = true;
        downloads.start(hash, choice.file, browserOnly);
        close();
      }
      actions.append($('<div class="simple-button selector"></div>').text('Скачать')
        .on('hover:enter', function () { start(false); }));
      if (!downloads.android() && typeof window.showSaveFilePicker === 'function') {
        actions.append($('<div class="simple-button selector"></div>').text(downloads.labels.browser)
          .on('hover:enter', function () { start(true); }));
      }
      actions.append($('<div class="simple-button selector"></div>')
        .text(choices.length === 1 ? 'Отмена' : 'Выбрать другой файл')
        .on('hover:enter', choices.length === 1 ? close : selectFile));
      html.append(actions);
      Modal.title('Начать скачивание?');
      Modal.update(html);
    }

    function selectFile() {
      var html = $('<div class="torrent-files"></div>');
      choices.forEach(function (choice) {
        var row = $('<div class="torrent-file selector"></div>');
        row.append($('<div class="torrent-file__title"></div>').text(choice.details.name));
        row.append($('<div class="torrent-file__size"></div>').text(Utils$1.bytesToSize(choice.details.size)));
        row.on('hover:enter', function () { confirm(choice); });
        html.append(row);
      });
      Modal.title('Выберите файл для скачивания');
      Modal.update(html);
    }

    if (choices.length === 1) return confirm(choices[0]);
    if (choices.length > 1) return selectFile();
    Modal.update(Template.get('error', {
      title: Lang.translate('empty_title'),
      text: Lang.translate('torrent_parser_nofiles')
    }));
  }

  function chooseTorrentPlayback(entries, movie, scope) {
    var primary = entries.filter(function (entry) {
      return !/(?:^|[\\s./_\\\\-])(?:sample|trailer|тизер|трейлер|семпл)(?:$|[\\s./_\\\\-])/i.test(entry.path);
    });
    if (!primary.length) primary = entries;
    var serial = movie.name || movie.original_name || movie.number_of_seasons || primary.some(function (entry) {
      return Number(entry.episode) > 0;
    });
    if (serial && (scope.season || scope.episode)) {
      var selected = primary.filter(function (entry) {
        return (!scope.season || Number(entry.season) === scope.season)
          && (!scope.episode || Number(entry.episode) === scope.episode);
      });
      var only = primary.length === 1 && primary[0];
      if (selected.length || !only || (scope.episode && Number(only.episode) > 0)
          || (scope.season && Number(only.season) > 0 && Number(only.season) !== scope.season)) primary = selected;
    }
    if (!primary.length) return null;
    var ongoing = primary.filter(function (entry) {
      var progress = entry.timeline.percent;
      return progress > 0 && progress < 95;
    });
    if (ongoing.length) return ongoing[ongoing.length - 1];
    if (serial) {
      return primary.find(function (entry) { return Number(entry.episode) > 0; }) || primary[0];
    }
    return primary.reduce(function (best, entry) {
      return Number(entry.length) > Number(best.length) ? entry : best;
    });
  }

""")
    start = source.index("  function list$2(items, params) {")
    stop = source.index("  function opened(call) {", start)
    replace(source[start:stop], """  function playTorrentFiles(items, params) {
    var session = SERVER;
    var hash = session.hash;
    var movie = params.movie;
    var playlist = items.map(function (file) {
      var exe = file.path.split('.').pop().toLowerCase();
      var info = Torserver.parse({
        movie: movie,
        files: items,
        filename: file.path_human,
        path: file.path,
        is_file: formats_individual.indexOf(exe) >= 0
      });
      var timeline = Timeline$2.view(info.hash, info.by_title && (!info.serial || info.episode)
        ? Timeline$2.link(movie, info.season, info.episode) : null);
      if (movie.runtime) timeline.duration = movie.runtime * 60;
      var saved = params.viewed.find(function (view) { return view.file_index == file.id; });
      if (Storage.field('torrserver_tracktimecode') && saved && saved.timecode > 0) {
        timeline.time = saved.timecode;
        if (timeline.duration > 0) timeline.percent = Math.min(100, Math.round(timeline.time / timeline.duration * 100));
        Timeline$2.update(timeline);
      }

      return Object.assign({}, file, {
        title: Utils$1.clearHtmlTags((info.serial ? file.path_human : movie.title) || file.path_human || file.path),
        first_title: movie.name || movie.title,
        season: info.season,
        episode: info.episode,
        card: movie,
        url: Torserver.stream(file.path, hash, file.id),
        torrent_hash: hash,
        ffprobe: session.object && session.object.ffprobe || false,
        timeline: timeline,
        thumbnail: movie.backdrop_path ? Api.img(movie.backdrop_path) : movie.img,
        subtitle: info.episode ? Lang.translate('torrent_serial_episode') + ': ' + info.episode : '',
        subtitles: parseSubs(file.path, params.files),
        exe: exe,
        viewed: function (time) {
          if (Storage.field('torrserver_tracktimecode')) Torserver.viewedSet(hash, file.id, time);
        }
      });
    });
    var selected = chooseTorrentPlayback(playlist, movie, session.playOnOpen || {});
    if (!selected) {
      Modal.update(Template.get('error', {
        title: Lang.translate('empty_title'),
        text: playlist.length ? 'В раздаче нет выбранной серии.' : Lang.translate('torrent_parser_nofiles')
      }));
      return;
    }

    Modal.close();
    if (navigator.userAgent.toLowerCase().indexOf('android') >= 0 && !Platform.is('android') && !Torserver.gstWork()) {
      close$5();
      return Platform.install('apk');
    }
    var back = callback_back;
    var opened = callback$1;
    callback_back = false;
    callback$1 = false;
    var element = Object.assign({}, selected, {
      playlist: playlist,
      onTorrentClose: function () {
        if (SERVER === session) {
          callback_back = back;
          close$5();
        } else if (back) back();else Controller.toggle('content');
      }
    });
    preload(element, function () {
      if (SERVER !== session) return;
      if (movie.id) Favorite.add('history', movie, 100);
      Lampa.Listener.send('torrent_file', { type: 'list_open', items: playlist, params: params });
      Player.play(element);
      Player.playlist(playlist);
      if (opened) opened();
      Lampa.Listener.send('torrent_file', { type: 'onenter', element: element, items: playlist, params: params });
      Lampa.Listener.send('torrent_file', { type: 'list_close' });
    }, usesAndroidPlayer('player_torrent') ? androidPreloadUrl(element) : undefined);
  }

""")
    replace(
        "    if (!SERVER.downloadOnly && !SERVER.keepForDownload) Torserver.drop(SERVER.hash);",
        "    if (SERVER.hash && !SERVER.downloadOnly && !SERVER.keepForDownload) Torserver.drop(SERVER.hash);",
    )
    replace("    document.removeEventListener('visibilitychange', viewed_listener);\n", "")
    replace("    clearInterval(autostart_timer);\n", "")
    replace(
        "    callback_back = false;\n    SERVER = {};",
        "    callback_back = false;\n    callback$1 = false;\n    SERVER = {};",
    )
    replace(
        "      work = data; // Если есть реклама, то показываем её, затем запускаем плеер",
        "      work = data; // Если есть реклама, то показываем её, затем запускаем плеер\n"
        "      if (typeof data.onTorrentClose === 'function') callback$2 = data.onTorrentClose;",
    )
    replace(
        "          Torrent.start(element, object.movie);",
        """          var selected = _this4.getFilterData();
          var seasons = Arrays.toArray(selected.season);
          var episodes = Arrays.toArray(selected.episode);
          Torrent.start(element, object.movie, false, {
            season: Number(object.season || (seasons.length === 1 && seasons[0])) || 0,
            episode: Number(object.episode || (episodes.length === 1 && episodes[0])) || 0
          });""",
    )
    replace(
        """      var key = keepFocus && last && $(last).data('torrent-key');
      var pages""",
        """      var key = keepFocus && last && $(last).data('torrent-key');
      var focusDownload = keepFocus && last && $(last).hasClass('hc-torrent-download');
      var pages""",
    )
    replace(
        "      if (last) scroll.update(last);else scroll.reset();\n      if (keepFocus && scanActive",
        """      if (focusDownload && last) last = $(last).siblings('.hc-torrent-download')[0] || last;
      if (last) scroll.update(last);else scroll.reset();
      if (keepFocus && scanActive""",
    )
    replace(
        "        scroll.append(item);\n        if (append) Controller.collectionAppend(item);",
        """        if (homecinemaDownload()) {
          var label = 'Скачать на устройство';
          var download = $('<button type="button" class="hc-torrent-download selector">'
            + '<span class="hc-torrent-download__icon" aria-hidden="true"><span></span></span></button>')
            .attr({ title: label, 'aria-label': label })
            .data('torrent-key', item.data('torrent-key'))
            .on('hover:focus hover:touch hover:hover', function () {
              last = this;
              scroll.update($(this), true);
            }).on('hover:enter', function () {
              last = this;
              element.poster = object.movie.img;
              Torrent.start(element, object.movie, true);
            });
          scroll.append($('<div class="hc-torrent-row"></div>').append(item, download));
          if (append) Controller.collectionAppend(item.add(download));
        } else {
          scroll.append(item);
          if (append) Controller.collectionAppend(item);
        }""",
    )
    start = source.index("  var WatchedHistory = ")
    stop = source.index("  function Listener(movie) {", start)
    replace(source[start:stop], """  function saveWatchedHistory(movie, fields) {
    var fileId = Utils$1.hash(movie.number_of_seasons ? movie.original_name : movie.original_title);
    var watched = Storage.cache('online_watched_last', 5000, {});
    if (!watched[fileId]) watched[fileId] = {};
    Arrays.extend(watched[fileId], fields, true);
    Storage.set('online_watched_last', watched);
  }

""")
    replace("    var history = new WatchedHistory(object.movie);\n", "")
    replace("        scroll.append(history.render(true));\n", "")
    replace(
        "          history.set({\n            balanser_name: 'Torrent',",
        "          saveWatchedHistory(object.movie, {\n            balanser_name: 'Torrent',",
    )
    replace(
        "          history.set({\n            balanser_name: 'Torrent'\n",
        "          saveWatchedHistory(object.movie, {\n            balanser_name: 'Torrent'\n",
    )
    start = source.index("    function drawDevice() {")
    stop = source.index("    function scanPending() {", start)
    replace(source[start:stop], """    function drawDevice() {
      if (!deviceQuality || !deviceQuality.describe) return;
      var facts = panel.find('.hc-device__facts');
      var codecs = panel.find('.hc-device__codecs');
      var states = {
        smooth: 'плавно', choppy: 'рывки', unsupported: 'нет',
        type: 'распознан', unknown: 'неизвестно'
      };
      codecs.text('Проверяем кодеки…');
      Promise.resolve().then(function () {
        return deviceQuality.describe(playback);
      }).then(function (info) {
        if (!results) return;
        var box = info.kind.indexOf('hdmi-') === 0;
        var tv = info.kind === 'tv-system' || info.kind === 'tv-browser';
        var nativeDisplay = info.kind === 'hdmi-native' || info.kind === 'tv-system' || info.kind === 'android-display';
        var display = info.display;
        if (box) {
          display = 'HDMI ' + (display || 'неизвестен');
          if (info.kind === 'hdmi-manual') display += ' · вручную';
        } else if (display && !nativeDisplay) display = '≈ ' + display;
        if (display && info.hz) display += ' · ' + info.hz + ' Гц';

        var hdr = info.hdr || (box ? 'HDR не определён' : '');
        if (hdr && tv && !info.hdrReported) hdr += ' · браузер';
        var heading = info.model || (box || tv ? 'Телевизор' : 'Устройство');
        facts.empty().append($('<span class="hc-device__title"></span>').text(heading));
        [display, hdr, info.platform, info.nativePlayer ? 'Плеер Media3' : info.externalPlayer && 'Внешний плеер',
          !tv && !box && info.threads && info.threads + ' потоков ЦП',
          !tv && !box && info.memory && '≈ ' + info.memory + ' ГБ ОЗУ',
          info.ratio && info.ratio !== 1 && 'Масштаб ×' + info.ratio,
          info.limit && 'Лимит ' + info.limit].forEach(function (value) {
          if (value) facts.append($('<span class="hc-device__fact"></span>').text(value));
        });

        codecs.empty().append($('<span class="hc-device__codec-label"></span>')
          .text((box ? 'WebView' : 'Браузер') + ' · 1080p / 4K · 30 кадр/с'));
        info.codecs.forEach(function (codec) {
          var hd = states[codec.states[0]] || states.unknown;
          var uhd = states[codec.states[1]] || states.unknown;
          var hint = codec.name + ' · 1080p ' + hd + ' · 4K ' + uhd;
          var chip = $('<span class="hc-device__codec"></span>').attr('title', hint);
          chip.append($('<span class="hc-device__codec-name"></span>').text(codec.name));
          chip.append($('<span class="hc-device__codec-state"></span>').text(hd === uhd ? hd : hd + ' / ' + uhd));
          codecs.append(chip);
        });
      }).catch(function () {
        if (results) codecs.text('Сведения о декодере недоступны');
      });
    }

""")
    return source


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    args.output.write_text(patch(args.original.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
