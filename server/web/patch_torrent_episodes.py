"""Show verified torrent quality and audio on catalog cards."""

from patch_aio_player import patch as patch_aio_player


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one episode integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    replace(
        "    if (window.homecinemaCatalog && (directSearch || (usesIndexer && !links.length))) {",
        """    if (window.homecinemaCatalog) {""",
    )
    replace(
        "        params.from_search && !(params.movie && params.movie.hc_direct_search) ? null : params.movie, {",
        """        params.from_search && !(params.movie && (params.movie.hc_direct_search
          || params.movie.id)) ? null : params.movie, {""",
    )
    replace(
        "    if (!SERVER.downloadOnly && Platform.is('android') && !Storage.field('internal_torrclient')) {",
        """    if (!SERVER.downloadOnly && !Number.isInteger(element.homecinema_file_id)
        && Platform.is('android') && !Storage.field('internal_torrclient')) {""",
    )
    replace(
        "  function hash() {\n    Torserver.hash({\n      title: SERVER.object.title,\n      link: SERVER.object.MagnetUri || SERVER.object.Link,",
        r"""  function hash() {
    var link = SERVER.object.MagnetUri || SERVER.object.Link;
    var path = String(link || '').slice(location.origin.length);
    var local = link && link.indexOf(location.origin + '/') === 0 &&
      /^\/parser\/catalog\/torrent\/[0-9a-f]{48}$/.test(path);
    Torserver.hash({
      title: SERVER.object.title,
      link: local && Torserver.url() === location.origin + '/torrserver' ? 'http://127.0.0.1:19091' + path : link,""",
    )
    replace(
        "      showDownloadFiles(SERVER.hash, plays);",
        """      var fileId = SERVER.object && SERVER.object.homecinema_file_id;
      showDownloadFiles(SERVER.hash, Number.isInteger(fileId) ? plays.filter(function (file) {
        return Number(file.id) === fileId;
      }) : plays);""",
    )
    replace(
        "  function chooseTorrentPlayback(entries, movie, scope) {",
        """  function chooseTorrentPlayback(entries, movie, scope) {
    if (Number.isInteger(scope.fileId)) {
      return entries.find(function (entry) { return Number(entry.id) === scope.fileId; }) || null;
    }""",
    )
    replace(
        "        ffprobe: session.object && session.object.ffprobe || false,",
        """        ffprobe: session.object && (!Number.isInteger(session.object.homecinema_file_id)
          || Number(file.id) === session.object.homecinema_file_id) && session.object.ffprobe || false,""",
    )
    replace(
        "            episode: Number(object.episode || (episodes.length === 1 && episodes[0])) || 0\n          });",
        """            episode: Number(object.episode || (episodes.length === 1 && episodes[0])) || 0,
            fileId: element.homecinema_file_id
          });""",
    )
    replace(
        "    var trackIndex;\n    var panel;",
        """    var trackIndex;
    var verifiedBrowse = window.homecinemaCatalog && (object.movie.id || object.movie.hc_direct_search);
    var seriesBrowse = verifiedBrowse && !object.movie.hc_direct_search
      && (object.movie.media_type === 'tv' || object.movie.number_of_seasons > 0 || object.movie.name);
    if (seriesBrowse) {
      var initialSeason = Number(object.season);
      var initialEpisode = Number(object.episode);
      object.season = object.season != null && Number.isInteger(initialSeason) && initialSeason >= 0 ? initialSeason : 1;
      object.episode = Number.isInteger(initialEpisode) && initialEpisode > 0 ? initialEpisode : 1;
    }
    var detailsRequest = new AbortController();
    var releaseAudioObserver = verifiedBrowse ? window.homecinemaCatalog.observeReleaseAudio(detailsRequest.signal) : null;
    var openingRelease = false;
    var checkingEpisode = false;
    var releaseSearchPending = false;
    var releaseSources = {};
    var releaseQuality = 'default';
    var releaseAudio = 'all';
    var releaseLimit = 20;
    var episodeRequest;
    var panel;""",
    )
    replace(
        "        scanNetwork.timeout(20000);",
        "        scanNetwork.timeout(verifiedBrowse ? 35000 : 20000);",
    )
    replace(
        "        if (!deviceQuality) {\n          display();",
        "        if (verifiedBrowse || !deviceQuality) {\n          display();",
    )
    replace(
        """      drawDevice();

      Parser.get(Object.assign""",
        """      if (verifiedBrowse) {
        panel = $('<section class="hc-device__progress" role="status"></section>');
      } else drawDevice();

      Parser.get(Object.assign""",
    )
    replace(
        "      panel.find('.hc-device__progress').text(status);",
        "      (verifiedBrowse ? panel : panel.find('.hc-device__progress')).text(status);",
    )
    replace(
        "      Parser.get(Object.assign({}, object, { homecinema_progress: true }), function (data) {",
        """      if (!verifiedBrowse) Parser.get(Object.assign({}, object, { homecinema_progress: true }), function (data) {""",
    )
    replace(
        "      files.appendHead(panel);\n    };",
        """      files.appendHead(panel);
      if (verifiedBrowse) {
        results = { Results: [] };
        releaseSearchPending = true;
        this.build();
        Layer.update(scroll.render(true));
        this.activity.loader(false);
        this.activity.toggle();
        searchReleases();
      }
    };""",
    )
    replace(
        "    this.buildSorted = function () {\n      var need = torrentSort();",
        "    this.buildSorted = function () {\n      if (verifiedBrowse) return;\n      var need = torrentSort();",
    )
    replace(
        "    this.sortResults = function (need) {\n      if (deviceRanks",
        "    this.sortResults = function (need) {\n      if (verifiedBrowse) return;\n      if (deviceRanks",
    )
    replace(
        """      if ((object.movie.original_language == 'ja' || object.movie.original_language == 'zh') && object.movie.genres.find(function (g) {""",
        """      if (!verifiedBrowse && (object.movie.original_language == 'ja' || object.movie.original_language == 'zh') && (object.movie.genres || []).find(function (g) {""",
    )
    replace(
        "      if (voiceTracks) {\n        trackIndex = voiceTracks.index(results.Results, knownVoices);",
        """      if (verifiedBrowse) {
        filter.set('filter', []);
        return;
      }
      if (voiceTracks) {
        trackIndex = voiceTracks.index(results.Results, knownVoices);""",
    )
    replace(
        """      var key = keepFocus && last && $(last).data('torrent-key');""",
        """      if (releaseAudioObserver) releaseAudioObserver.reset();
      var key = keepFocus && last && $(last).data('torrent-key');
      var episodeControl = keepFocus && last && $(last).data('episode-control');
      var audioCheck = keepFocus && last && $(last).hasClass('hc-release-audio-check');""",
    )
    replace(
        """      if (focusDownload && last) last = $(last).siblings('.hc-torrent-download')[0] || last;""",
        """      if (verifiedBrowse && (episodeControl || !last)) {
        var controls = scroll.render().find('.hc-episode-control');
        last = controls.filter(function () { return $(this).data('episode-control') === episodeControl; })[0] || last || controls[0];
      }
      if (audioCheck && last) last = $(last).find('.hc-release-audio-check')[0] || last;
      if (focusDownload && last) last = $(last).siblings('.hc-torrent-download')[0] || last;""",
    )
    replace(
        """    this.selectedFilter = function () {
      var need = this.getFilterData(),""",
        """    this.selectedFilter = function () {
      if (verifiedBrowse) return;
      var need = this.getFilterData(),""",
    )
    replace(
        """    this.filtred = function () {
      var filter_data = this.getFilterData();""",
        """    this.filtred = function () {
      if (verifiedBrowse) {
        var catalogRows = results.Results;
        if (releaseQuality === 'default') {
          var regular = catalogRows.filter(function (row) { return !isScreener(row); });
          filtered = regular.length ? regular : catalogRows;
        } else {
          filtered = releaseQuality === 'all' ? catalogRows : catalogRows.filter(function (row) {
            return (row.homecinema_quality || 'unknown') === releaseQuality;
          });
        }
        filtered = filtered.filter(function (row) {
          return window.homecinemaCatalog.audioMatch(row, releaseAudio, object.movie.original_language);
        });
        return;
      }
      var filter_data = this.getFilterData();""",
    )
    replace(
        """    this.showResults = function () {
      total_pages = Math.ceil(filtered.length / 20);""",
        """    function releaseIcon(name) {
      return $('<span class="hc-release-icon" aria-hidden="true"><svg><use xlink:href="#sprite-' + name + '"></use></svg></span>');
    }

    function releaseLabel(label, icon) {
      return $('<span class="hc-release-label"></span>').append(releaseIcon(icon), document.createTextNode(label));
    }

    function episodeControl(label, key, activate) {
      return $('<button type="button" class="simple-button selector hc-episode-control"></button>')
        .text(label).data('episode-control', key)
        .on('hover:focus hover:hover hover:touch', function () {
          last = this;
          scroll.update($(this), true);
        }).on('hover:enter', activate);
    }

    function chooseEpisode(season) {
      if (episodeRequest) episodeRequest.abort();
      var request = new AbortController();
      episodeRequest = request;
      window.homecinemaCatalog.seasonEpisodes(object.movie, season, TMDB$1.key(), request.signal).then(function (episodes) {
        if (!results || request.signal.aborted || !Activity.own(component)) return;
        if (!episodes.length) return Noty.show('Список серий недоступен');
        Select.show({
          title: 'Сезон ' + season,
          items: episodes.map(function (episode) {
            return { title: 'Серия ' + episode.episode_number, subtitle: episode.name,
              number: episode.episode_number, selected: season === object.season && episode.episode_number === object.episode };
          }),
          onBack: function () { Controller.toggle('content'); },
          onSelect: function (item) {
            Activity.replace({ season: season, episode: item.number, page: 1 });
          }
        });
      }).catch(function () {
        if (results && !request.signal.aborted) Noty.show('Список серий недоступен');
      });
    }

    var component = this;

    function isScreener(row) {
      return /^(?:CAM|SCR|TS|TC)$/i.test(row.homecinema_release_type || '');
    }

    function searchReleases() {
      var catalog = window.homecinemaCatalog;
      var signal = detailsRequest.signal;
      catalog.withImdbId(object.movie, object, TMDB$1.key(), signal).then(function (movie) {
        if (!results || signal.aborted) return;
        var title = movie.title || movie.name || movie.original_title || movie.original_name || object.search;
        catalog.searchReleases(title, movie, object, signal, function (rows, pending, sources) {
          if (!results || !Activity.own(component)) return;
          releaseSearchPending = pending > 0;
          releaseSources = sources;
          results = { Results: rows };
          results.Results.forEach(decorateRelease);
          component.applyFilter(true);
        });
      });
    }

    function chooseQuality() {
      var available = Array.from(new Set(results.Results.map(function (row) {
        return row.homecinema_quality || 'unknown';
      })));
      var lines = window.homecinemaCatalog.qualityRank;
      available.sort(function (a, b) { return lines(b) - lines(a) || b.localeCompare(a); });
      var choices = [{ title: 'Все, кроме экранных копий', value: 'default' }, { title: 'Все раздачи', value: 'all' }];
      available.forEach(function (quality) {
        choices.push({ title: quality === 'unknown' ? 'Разрешение не определено' : quality, value: quality });
      });
      Select.show({
        title: 'Качество раздачи',
        items: choices.map(function (choice) {
          return Object.assign(choice, { selected: choice.value === releaseQuality });
        }),
        onBack: function () { Controller.toggle('content'); },
        onSelect: function (choice) {
          Controller.toggle('content');
          releaseQuality = choice.value;
          releaseLimit = 20;
          component.applyFilter(true);
        }
      });
    }

    var audioChoices = { all: 'Любое аудио', ru: 'Русский', original: 'Оригинал', unknown: 'Язык не указан' };

    function chooseAudio() {
      Select.show({
        title: 'Язык аудио',
        items: Object.keys(audioChoices).map(function (value) {
          return { title: audioChoices[value], value: value, selected: value === releaseAudio };
        }),
        onBack: function () { Controller.toggle('content'); },
        onSelect: function (choice) {
          Controller.toggle('content');
          releaseAudio = choice.value;
          releaseLimit = 20;
          component.applyFilter(true);
        }
      });
    }

    function showAioReleases() {
      scroll.body().addClass('torrent-list');
      if (seriesBrowse) {
        var picker = $('<div class="hc-episode-controls hc-release-picker" role="group" aria-label="Сезон и серия"></div>');
        var seasons = (object.movie.seasons || []).filter(function (season) {
          return season.episode_count > 0 && Number.isInteger(season.season_number);
        }).map(function (season) { return season.season_number; });
        if (!seasons.length) {
          for (var season = 1; season <= (object.movie.number_of_seasons || 1); season++) seasons.push(season);
        }
        var seasonButton = episodeControl('Сезон ' + object.season, 'season', function () {
          Select.show({
            title: 'Сезон',
            items: seasons.map(function (season) {
              return { title: 'Сезон ' + season, number: season, selected: season === object.season };
            }),
            onBack: function () { Controller.toggle('content'); },
            onSelect: function (item) {
              Controller.toggle('content');
              chooseEpisode(item.number);
            }
          });
        });
        var episodeButton = episodeControl('Серия ' + object.episode, 'episode', function () { chooseEpisode(object.season); });
        picker.append($('<div class="hc-release-picker__field"></div>').append(
          releaseLabel('Сезон', 'folder'), seasonButton.attr('aria-haspopup', 'dialog').append(releaseIcon('backward'))),
        $('<div class="hc-release-picker__field"></div>').append(
          releaseLabel('Серия', 'play'), episodeButton.attr('aria-haspopup', 'dialog').append(releaseIcon('backward'))));
        scroll.append(picker);
      }

      if (results.Results.length) {
        var qualityText = releaseQuality === 'unknown' ? 'Разрешение не определено'
          : releaseQuality === 'default' ? 'Качество раздачи' : releaseQuality === 'all' ? 'Все раздачи' : releaseQuality;
        var controls = $('<div class="hc-release-options" role="group" aria-label="Фильтры раздач"></div>');
        controls.append(episodeControl(qualityText, 'quality', chooseQuality).attr('aria-haspopup', 'dialog'),
          episodeControl(audioChoices[releaseAudio], 'audio', chooseAudio).attr('aria-haspopup', 'dialog'));
        scroll.append(controls);
      }
      var unavailable = Object.keys(releaseSources).filter(function (name) { return releaseSources[name] === false; });
      if (releaseSearchPending || unavailable.length) {
        var status = releaseSearchPending ? 'Идёт поиск раздач…'
          : 'Часть источников недоступна (' + unavailable.join(', ') + ')';
        scroll.append($('<div class="hc-episode-message" role="status"></div>').text(status));
      }
      total_pages = 1;
      if (filtered.length) {
        component.append(filtered.slice(0, releaseLimit));
        if (filtered.length > releaseLimit) {
          scroll.append(episodeControl('Показать ещё', 'more', function () {
            releaseLimit += 20;
            component.applyFilter(true);
          }));
        }
      } else if (!releaseSearchPending) {
        var message = results.Results.length ? 'Нет раздач по выбранным фильтрам'
          : unavailable.length ? 'Доступные источники не вернули раздач' : 'Раздачи не найдены';
        scroll.append($('<div class="hc-episode-message" role="status"></div>').text(message));
      }
    }

    this.showResults = function () {
      if (verifiedBrowse) {
        showAioReleases();
        files.appendFiles(scroll.render());
        return;
      }
      total_pages = Math.ceil(filtered.length / 20);""",
    )
    replace(
        """      scanNetwork.clear();
      network.clear();
      Parser.clear();""",
        """      scanNetwork.clear();
      if (episodeRequest) episodeRequest.abort();
      detailsRequest.abort();
      network.clear();
      Parser.clear();""",
    )
    replace(
        "          if (Navigator.canmove('right')) Navigator.move('right');else filter.render().find('.filter--filter').trigger('hover:enter');",
        """          if (Navigator.canmove('right')) Navigator.move('right');
          else if (!verifiedBrowse) filter.render().find('.filter--filter').trigger('hover:enter');""",
    )
    replace(
        "          var voice = Arrays.clone(element.info && element.info.voices ? element.info.voices : []);",
        "          var voice = Arrays.clone(!verifiedBrowse && element.info && element.info.voices ? element.info.voices : []);",
    )
    replace(
        "          var audio = element.ffprobe.filter(function (a) {",
        "          var audio = verifiedBrowse ? [] : element.ffprobe.filter(function (a) {",
    )
    replace(
        "          var quality = general.resolution || (element.info && element.info.quality ? Utils$1.qualityToText(element.info.quality + 'p') : '');",
        "          var quality = verifiedBrowse ? element.homecinema_quality : general.resolution || (element.info && element.info.quality ? Utils$1.qualityToText(element.info.quality + 'p') : '');",
    )
    replace(
        " : (object.movie.runtime ? Utils$1.calcBitrate(element.Size, object.movie.runtime) : 0);",
        " : (!verifiedBrowse && object.movie.runtime ? Utils$1.calcBitrate(element.Size, object.movie.runtime) : 0);",
    )
    replace(
        "      if (keepFocus && scanActive && Controller.enabled().name === 'content' && last) {",
        "      if (keepFocus && (scanActive || verifiedBrowse) && Controller.enabled().name === 'content' && last) {",
    )
    replace(
        """    network$2.timeout(1000 * Storage.field('parse_timeout'));
    var u = base_url + '/api/v2.0/indexers/'""",
        """    network$2.timeout(base_url === location.origin + '/parser' ? 52000 : 1000 * Storage.field('parse_timeout'));
    var u = base_url + '/api/v2.0/indexers/'""",
    )
    replace(
        """        }).on('hover:enter', function (e) {
          last = e.target;
          Torrent.opened(function () {
            _this4.mark(element, item, true);""",
        """        }).on('hover:enter', function (e) {
          last = e.target;
          if (verifiedBrowse || element.homecinema_aio) {
            var catalog = window.homecinemaCatalog;
            var movie = object.movie;
            function markPlaying() {
              _this4.mark(element, item, true);
              if (movie.id) Favorite.add('history', movie, 100);
            }
            var season = seriesBrowse ? object.season : undefined;
            var episode = seriesBrowse ? object.episode : undefined;
            var key = Timeline$2.link(movie, season, episode);
            var timeline = Timeline$2.view(Utils$1.hash(key ? indexKey(key) : element.Title), key);
            if (seriesBrowse || !element.homecinema_aio) {
              if (checkingEpisode || openingRelease || Player.opened()) return;
              checkingEpisode = true;
              Noty.show('Проверяю файлы раздачи…');
              return catalog.episodeOptions(element, detailsRequest.signal).then(function (files) {
                if (!Activity.own(component) || detailsRequest.signal.aborted) return;
                if (!files.length) return Noty.show(seriesBrowse
                  ? 'В раздаче нет файла выбранной серии' : 'В раздаче нет видеофайлов');
                function playFile(file) {
                  return playRelease(file.ticket === element.homecinema_aio ? element : { homecinema_aio: file.ticket });
                }
                if (files.length === 1) return playFile(files[0]);
                Select.show({
                  title: seriesBrowse ? 'Выбрать файл серии' : 'Выбрать видеофайл',
                  items: files.map(function (file) {
                    return { title: file.name, subtitle: file.size ? Utils$1.bytesToSize(file.size) : '', file: file };
                  }),
                  onBack: function () { Controller.toggle('content'); },
                  onSelect: function (choice) { Controller.toggle('content'); playFile(choice.file); }
                });
              }).catch(function () {
                if (!detailsRequest.signal.aborted) Noty.show('Не удалось получить список файлов раздачи');
              }).finally(function () { checkingEpisode = false; });
            }
            return playRelease(element);

            function playRelease(playable) {
              if (openingRelease || Player.opened()) return;
              openingRelease = true;
              if (!playable.homecinema_audio_verified) Noty.show('Готовлю видео…');
              return catalog.readAioTracks(playable, detailsRequest.signal, true).then(function () {
                if (detailsRequest.signal.aborted || !Activity.own(component) || Player.opened()) return;
                if (playable === element && element.homecinema_audio_verified && renderAudio) renderAudio();
                var playback = catalog.prepareAioPlayback(playable, movie.original_language, null, knownVoices);
                if (playback.mode === 'compatible') Noty.show('Режим совместимости · до 720p');
                var tracks = playback.tracks.map(function (track) {
                  var option = { name: track.label, ignore_translate: true, selected: track.index === playback.selected };
                  Object.defineProperty(option, 'enabled', {
                    get: function () { return track.index === playback.selected; },
                    set: function (enabled) {
                      if (enabled && track.index !== playback.selected && aioPlayback() === playback) {
                        seekAio(videoPosition(), track.index, !PlayerVideo.video().paused);
                      }
                    }
                  });
                  return option;
                });
                Player.play({
                  url: playback.url(0, playback.selected),
                  title: movie.name || movie.title || element.Title,
                  card: movie,
                  season: season,
                  episode: episode,
                  timeline: timeline,
                  voiceovers: tracks,
                  subtitles: playback.subtitles,
                  launch_player: 'lampa',
                  homecinemaPlayback: playback
                });
                markPlaying();
              }).catch(function () {
                if (!detailsRequest.signal.aborted) Noty.show('Не удалось открыть видео из раздачи');
              }).finally(function () { openingRelease = false; });
            }
          }
          Torrent.opened(function () {
            _this4.mark(element, item, true);""",
    )
    replace(
        """        }).on('hover:long', function () {
          var enabled = Controller.enabled().name;""",
        """        }).on('hover:long', function () {
          if (verifiedBrowse || element.homecinema_aio) return;
          var enabled = Controller.enabled().name;""",
    )
    replace(
        """        if (homecinemaDownload()) {
          var label = 'Скачать на устройство';""",
        """        if (!verifiedBrowse && !element.homecinema_aio && homecinemaDownload()) {
          var label = 'Скачать на устройство';""",
    )
    replace(
        """        if (!bitrate) item.find('.bitrate').remove();""",
        """        var renderAudio;
        if (verifiedBrowse) {
          item.addClass('hc-release-card').data('torrent-key', element.homecinema_id);
          if (!element.PublishDate || element.PublishDate.indexOf('1970-01-01') === 0) item.find('.torrent-item__date').remove();
          if (element.Seeders == null) item.find('.torrent-item__seeds').remove();
          if (element.Peers == null) item.find('.torrent-item__grabs').remove();
          if (!element.Size) item.find('.torrent-item__size').remove();
          var details = item.find('.torrent-item__ffprobe');
          var check;
          renderAudio = function () {
            var badges = window.homecinemaCatalog.releaseBadges(element);
            var keepCheck = check && (!element.homecinema_audio_verified || last === check[0]);
            if (check) check.detach();
            details.empty();
            if (seriesBrowse && element.general && element.general.season) {
              var episode = [element.general.season, element.general.episodes].filter(Boolean).join(' · ');
              details.append($('<div class="m-general"></div>').text('S' + episode));
            }
            badges.forEach(function (badge) {
              details.append($('<div></div>').addClass('m-' + badge.media)
                .attr('title', badge.detail).text(badge.value));
            });
            if (keepCheck) {
              if (element.homecinema_audio_verified) check.text('Аудио проверено').attr('aria-disabled', 'true');
              details.append(check);
            }
            details.toggleClass('hide', !details.children().length);
            var rate = Number(element.media_bitrate) / 1000000;
            var bitrateLabel = item.find('.bitrate');
            bitrateLabel.toggleClass('hide', !rate);
            if (rate > 0) bitrateLabel.find('span').text(rate.toFixed(2) + ' ' + Lang.translate('torrent_item_mb'));
          };
          if (element.homecinema_aio && !element.homecinema_audio_verified) {
            var audioStatus = $('<div class="hc-release-audio-status" role="status"></div>');
            function checkTracks(manual) {
              if (element.homecinema_audio_verified || check.attr('aria-busy') === 'true') return Promise.resolve();
              check.attr('aria-busy', 'true');
              if (manual) audioStatus.text('Проверяю дорожки…');
              return window.homecinemaCatalog.readAioTracks(element, detailsRequest.signal, manual || element.homecinema_ready)
                .then(function (verified) {
                  if (detailsRequest.signal.aborted) return;
                  check.removeAttr('aria-busy');
                  if (!item[0].isConnected) return;
                  if (verified) {
                    if (window.homecinemaCatalog.audioMatch(element, releaseAudio, object.movie.original_language)) {
                      renderAudio();
                    } else {
                      component.applyFilter(true);
                    }
                  }
                  if (manual) audioStatus.text(verified ? 'Дорожки проверены' : 'Не удалось прочитать дорожки');
                });
            }
            check = $('<button type="button" class="selector hc-release-audio-check"></button>')
              .text('Проверить аудио')
              .data('torrent-key', item.data('torrent-key'))
              .on('hover:focus hover:touch hover:hover', function (event) {
                event.stopPropagation();
                last = this;
                scroll.update($(this), true);
              }).on('hover:enter', function (event) {
                event.stopPropagation();
                checkTracks(true);
              });
            item.find('.torrent-item__details').before(audioStatus);
            releaseAudioObserver.watch(item[0], element, function () { return checkTracks(false); }, renderAudio);
          }
          renderAudio();
        }
        if (!verifiedBrowse && !bitrate) item.find('.bitrate').remove();""",
    )
    return patch_aio_player(source)
