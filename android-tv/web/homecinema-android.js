(function () {
    'use strict';

    var bridge = window.HomeCinemaNative;
    if (!bridge || typeof bridge.postMessage !== 'function') return;

    var nextId = 0;
    var pending = new Map();
    var progress = new Map();

    function send(action, fields) {
        bridge.postMessage(JSON.stringify(Object.assign({ action: action }, fields)));
    }

    function mediaItem(item) {
        var timeline = item.timeline || {};
        var card = item.card || {};
        var title = String(item.title || '');
        var movieTitle = String(card.name || card.title || item.first_title || title);
        var imdb = card.imdb_id || (card.external_ids || {}).imdb_id;
        var episode = /^[1-9][0-9]{0,3}$/.test(String(item.season)) &&
            /^[1-9][0-9]{0,3}$/.test(String(item.episode)) && /^tt[0-9]{7,10}$/.test(imdb || '')
            ? { imdb: imdb, season: Number(item.season), number: Number(item.episode) } : null;
        return {
            url: item.url,
            title: title.slice(0, 250),
            movieTitle: movieTitle.slice(0, 250),
            subtitle: String(item.subtitle || (title !== movieTitle ? title : '')).slice(0, 250),
            key: String(timeline.hash || ''),
            episode: episode
        };
    }

    async function signTorrentStreams(items) {
        var targets = new Map();
        items.forEach(function (item) {
            if (!item.url) return;
            var url = new URL(item.url, location.href);
            if (url.origin !== location.origin || url.pathname.indexOf('/torrserver/stream/') !== 0) return;
            var hash = url.searchParams.get('link');
            var index = url.searchParams.get('index');
            if (!/^[a-f0-9]{40}$/i.test(hash || '') || !/^\d{1,6}$/.test(index || '')) {
                throw new Error('Недействительная ссылка на раздачу');
            }
            var target = url.pathname + '?' + new URLSearchParams({ link: hash, index: index, play: '1' });
            if (!targets.has(target)) targets.set(target, []);
            targets.get(target).push(item);
        });
        if (!targets.size) return;

        var keys = Array.from(targets.keys());
        var response = await fetch('/homecinema-media', {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ kind: 'stream', targets: keys })
        });
        if (!response.ok) throw new Error('Сервер не подтвердил доступ к видео');
        var signed = await response.json();
        if (!Array.isArray(signed) || signed.length !== keys.length) throw new Error('Неверный ответ сервера');
        keys.forEach(function (target, index) {
            var url = new URL(signed[index], location.origin);
            if (url.origin !== location.origin || url.pathname.indexOf('/torrserver/stream/') !== 0 ||
                !url.searchParams.has('hc_access')) throw new Error('Неверная ссылка для плеера');
            targets.get(target).forEach(function (item) { item.url = url.href; });
        });
    }

    async function openPlayer(url, data) {
        var current = mediaItem(data);
        current.url = url;
        var entries = data.playlist || [];
        var index = entries.findIndex(function (entry) {
            return entry.url === url || (current.key && entry.timeline && String(entry.timeline.hash) === current.key);
        });
        var start = index < 0 ? 0 : Math.max(0, index - 12);
        var playlist = entries.slice(start, start + (index < 0 ? 79 : 80)).map(mediaItem);
        if (index >= 0) playlist[index - start] = current;
        await signTorrentStreams(index < 0 ? [current].concat(playlist) : playlist);
        progress.clear();
        entries.slice(start, start + 80).concat(data).forEach(function (item) {
            if (item.timeline && item.timeline.hash) progress.set(String(item.timeline.hash), item.timeline);
        });
        send('play', { media: Object.assign({}, current, {
            position: Math.max(0, Number(data.position) || 0),
            audioIndex: Number.isInteger(data.audioIndex) ? data.audioIndex : -1,
            audioTitle: String(data.audioTitle || '').slice(0, 100),
            playlist: playlist
        }) });
    }

    bridge.onmessage = function (event) {
        var message = JSON.parse(event.data);
        if (message.action !== 'display' || !pending.has(message.id)) return;
        var callback = pending.get(message.id);
        pending.delete(message.id);
        callback(message.display);
    };

    window.homecinemaNative = {
        play: openPlayer,
        downloads: function () { send('downloads'); },
        display: function () {
            return new Promise(function (resolve) {
                var id = ++nextId;
                var timer = setTimeout(function () { pending.delete(id); resolve(null); }, 450);
                pending.set(id, function (answer) { clearTimeout(timer); resolve(answer); });
                send('display', { id: id });
            });
        }
    };

    var speech = window.HomeCinemaVoice;
    if (speech && typeof speech.postMessage === 'function') {
        var voiceCallback;
        speech.onmessage = function (event) {
            var callback = voiceCallback;
            voiceCallback = null;
            if (callback) callback(JSON.parse(event.data));
        };
        window.homecinemaNative.voiceSearch = function (language, onResult) {
            if (voiceCallback) return;
            voiceCallback = onResult;
            try {
                speech.postMessage(language);
            } catch (error) {
                voiceCallback = null;
                onResult({ error: 'Не удалось запустить голосовой поиск.' });
            }
        };
    }

    window.AndroidJS = {
        appVersion: function () {
            var version = /\bhomecinema_app\/(\d+)/.exec(navigator.userAgent);
            return 'HomeCinema-' + (version ? version[1] : '10');
        },
        openPlayer: function (url, json) {
            return openPlayer(url, JSON.parse(json)).catch(function (error) {
                Lampa.Noty.show(error.message);
            });
        },
        openBrowser: function (url) { send('open', { url: url }); },
        openYoutube: function (url) { send('open', { url: url }); },
        openTorrentLink: function (url) { send('open', { url: url }); },
        exit: function () { send('exit'); }
    };

    window.homecinemaNativeProgress = function (value) {
        JSON.parse(value).forEach(function (row) {
            var timeline = progress.get(row.key);
            if (!timeline || typeof timeline.handler !== 'function') return;
            var duration = row.duration || timeline.duration;
            if (!(duration > 0) || row.time < 0) return;
            var percent = Math.min(100, Math.round(row.time * 100 / duration));
            timeline.handler(percent, row.time, duration);
            timeline.percent = percent;
            timeline.time = row.time;
            timeline.duration = duration;
        });
        progress.clear();
    };
}());
