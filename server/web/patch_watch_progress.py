"""Show saved release positions and distinguish current and completed episodes."""


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one watch progress integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    replace(
        "  function list$2(items, params) {\n",
        """  var releaseProgressKey = 'homecinema_release_progress';

  function releaseProgressId(release) {
    if (!release) return '';
    var magnet = /[?&]xt=urn:btih:([a-z0-9]+)/i.exec(release.MagnetUri || release.Link || '');
    var hash = release.InfoHash || (magnet && magnet[1]);
    var identity = release.homecinema_id || (hash && hash.toLowerCase()) || release.Link || release.hash;
    return identity ? 'release:' + identity : '';
  }

  function hasWatchProgress(view) {
    return view.time > 0 || view.percent > 0;
  }

  function watchProgressLabel(view, current, episodeList) {
    if (view.percent >= 90) return 'Просмотрено';
    if (!hasWatchProgress(view)) return '';
    var label = episodeList ? (current ? 'Текущая серия' : 'В процессе') : 'Позиция';
    if (view.time > 0) {
      return label + ' · ' + Utils$1.secondsToTime(view.time);
    }
    return label + ' · ' + view.percent + '%';
  }

  function episodeWatchStatuses() {
    var rows = [];
    var pending = false;
    function refresh() {
      if (pending) return;
      pending = true;
      Promise.resolve().then(function () {
        pending = false;
        var current = null;
        rows.forEach(function (row) {
          var view = row.timeline;
          if (row.episode && hasWatchProgress(view) && view.percent < 90 &&
              (!current || view.updated >= current.timeline.updated)) current = row;
        });
        rows.forEach(function (row) {
          row.label.text(watchProgressLabel(row.timeline, current === row, row.episode))
            .toggleClass('hc-watch-progress--current', current === row)
            .toggleClass('hc-watch-progress--complete', row.timeline.percent >= 90);
        });
      });
    }
    return {
      add: function (container, timeline, episode) {
        var label = $('<div class="hc-watch-progress"></div>').appendTo(container);
        rows.push({ label: label, timeline: timeline, episode: episode });
        refresh();
      },
      refresh: refresh
    };
  }

  function renderReleaseProgress(item, release) {
    var records = Storage.get(releaseProgressKey, '{}');
    var record = records[releaseProgressId(release)];
    var status = item.find('.hc-watch-progress');
    var label = record ? watchProgressLabel(record, false, false) : release.viewed ? 'Открывали' : '';
    if (label && record && record.episode > 0) {
      label = 'Сезон ' + record.season + ', серия ' + record.episode + ' · ' + label;
    }
    status.text(label)
      .toggleClass('hc-watch-progress--current', Boolean(record && record.percent < 90))
      .toggleClass('hc-watch-progress--complete', Boolean(record && record.percent >= 90));
    item.find('.torrent-item__viewed').addClass('hide');
  }

  function saveReleaseProgress(id, file, info, percent, time) {
    if (!id) return;
    var records = Storage.get(releaseProgressKey, '{}');
    var previous = records[id];
    if (!(percent > 0 || time > 0) && (!previous || previous.file !== file)) return;
    delete records[id];
    if (percent > 0 || time > 0) {
      records[id] = {
        file: file,
        season: info.season,
        episode: info.serial ? info.episode : 0,
        percent: percent,
        time: Math.round(time || 0)
      };
      var keys = Object.keys(records);
      if (keys.length > 1000) delete records[keys[0]];
    }
    Storage.set(releaseProgressKey, records);
  }

  function list$2(items, params) {
    var releaseId = releaseProgressId(SERVER.object);
    var progress = episodeWatchStatuses();
""",
    )
    replace(
        """      if (element.img !== './img/img_broken.svg') element.thumbnail = element.img;
      item[0].visibility = 'hidden';""",
        """      var progressContainer = item.find('.torrent-serial__content');
      if (!progressContainer.length) item.addClass('hc-torrent-file-progress');
      progress.add(progressContainer.length ? progressContainer : item, view, Boolean(info.serial && info.episode));
      var savedTime = view.time;
      var savedPercent = view.percent;
      var saveTimeline = view.handler;
      view.handler = function (percent, time, duration) {
        if (time !== savedTime || percent !== savedPercent) {
          saveReleaseProgress(releaseId, element.id, info, percent, time);
          savedTime = time;
          savedPercent = percent;
          view.updated = Date.now();
        }
        saveTimeline(percent, time, duration);
        progress.refresh();
      };
      if (element.img !== './img/img_broken.svg') element.thumbnail = element.img;
      item[0].visibility = 'hidden';""",
    )
    start = source.index("            if (a.timeclear) {", source.index("  function list$2(items, params)"))
    end = source.index("            if (a.link) {", start)
    replace(source[start:end], source[start:end].replace(
        "              Timeline$2.update(view);",
        """              Timeline$2.update(view);
              saveReleaseProgress(releaseId, element.id, info, view.percent, view.time);
              savedTime = view.time;
              savedPercent = view.percent;
              view.updated = Date.now();
              progress.refresh();""",
    ))
    replace("        if (!document.hidden) refreshViewed(views);",
            "        if (!document.hidden) refreshViewed(views, progress.refresh);")
    replace("  function refreshViewed(views) {", "  function refreshViewed(views, refreshProgress) {")
    replace(
        """        Timeline$2.update(view);
      });
    }, function () {});
  }

  function autostart(item) {""",
        """        Timeline$2.update(view);
        view.updated = Date.now();
      });
      refreshProgress();
    }, function () {});
  }

  function autostart(item) {""",
    )
    replace(
        "        if (element.viewed) item.append('<div class=\"torrent-item__viewed\">' + Template.get('icon_viewed', {}, true) + '</div>');",
        """        $('<div class="hc-watch-progress"></div>').insertAfter(item.find('.torrent-item__title'));
        item.data('homecinema-release', element);
        renderReleaseProgress(item, element);""",
    )
    replace(
        """      if (!add) Storage.remove('torrents_view', element.hash);
    };""",
        """      if (!add) {
        Storage.remove('torrents_view', element.hash);
        var records = Storage.get(releaseProgressKey, '{}');
        delete records[releaseProgressId(element)];
        Storage.set(releaseProgressKey, records);
      }
      renderReleaseProgress(item, element);
    };""",
    )
    replace(
        """          Navigator.remove(files.render().find('.explorer-card__head-img')[0]);""",
        """          Navigator.remove(files.render().find('.explorer-card__head-img')[0]);
          scroll.render().find('.torrent-item').each(function () {
            var item = $(this);
            var release = item.data('homecinema-release');
            if (release) renderReleaseProgress(item, release);
          });""",
    )
    replace(
        """            var results = [v[season]];
            v[season].episodes.forEach(function (episode) {""",
        """            var results = [v[season]];
            var progress = episodeWatchStatuses();
            v[season].episodes.forEach(function (episode) {""",
    )
    replace(
        """                module: Helper$b.toggle(Helper$b.MASK.base, 'Line'),
                onEnter:""",
        """                module: Helper$b.toggle(Helper$b.MASK.base, 'Line'),
                homecinemaProgress: progress,
                onEnter:""",
    )
    replace(
        """      this.prefix.timeline.append(Timeline$2.render(this.data.timeline));""",
        """      var progress = this.data.params && this.data.params.homecinemaProgress;
      if (progress) progress.add(this.prefix.timeline, this.data.timeline, true);
      this.prefix.timeline.append(Timeline$2.render(this.data.timeline));""",
    )
    replace(
        """      if (Boolean(this.data.timeline.percent)) this.html.find('.season-episode__img').append(mark);""",
        """      var progress = this.data.params && this.data.params.homecinemaProgress;
      if (progress) progress.refresh();
      if (this.data.timeline.percent >= 90) this.html.find('.season-episode__img').append(mark);""",
    )
    return source
