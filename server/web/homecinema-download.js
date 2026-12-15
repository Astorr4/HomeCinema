(function () {
    'use strict';

    var video = /\.(mkv|mp4|m4v|webm|mov|avi|wmv|mpg|mpeg|ts|m2ts|vob|divx|asf|3gp|rm|rmvb|mts|trp|tp|dat)$/i;
    var sample = /(?:^|[\s./_\\-])(?:sample|trailer|тизер|трейлер|семпл)(?:$|[\s./_\\-])/i;
    var prefix = '/torrserver-download/';
    var pendingDownloads = new Set();
    var fileOrder = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

    async function post(url, body, signal, pending) {
        var response = await fetch(url, {
            method: 'POST', credentials: 'same-origin', signal: signal,
            headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
        });
        if (pending && response.status === 404) return {};
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.json();
    }

    function fileName(path) {
        var name = path.split(/[\\/]/).pop().replace(/[\x00-\x1f\x7f:*?"<>|\u202a-\u202e\u2066-\u2069]/g, '_').trim();
        var dot = name.lastIndexOf('.');
        var extension = name.slice(dot);
        var stem = name.slice(0, Math.min(dot, 170 - extension.length)).replace(/[\ud800-\udbff]$/, '');
        return (stem || 'Видео') + extension;
    }

    function videoFiles(metadata) {
        return (metadata.file_stats || []).filter(function (row) {
            return row && typeof row.path === 'string' && video.test(row.path) && !sample.test(row.path);
        }).map(function (row) {
            return {
                name: fileName(row.path), path: row.path.replace(/\\/g, '/'),
                index: Number(row.id), size: Number(row.length)
            };
        }).filter(function (file) {
            return Number.isInteger(file.index) && file.index >= 0 && file.index <= 999999 &&
                Number.isSafeInteger(file.size) && file.size > 0;
        }).sort(function (a, b) { return fileOrder.compare(a.path, b.path) || a.index - b.index; });
    }

    async function resolve(release, link, signal) {
        var url = '/torrserver/torrents';
        var target = new URL(link, location.origin);
        if (target.origin === location.origin && /^\/parser\/catalog\/torrent\/[0-9a-f]{48}$/.test(target.pathname)) {
            link = 'http://127.0.0.1:19091' + target.pathname;
        }
        var result = await post(url, { action: 'add', link: link, title: release.Title || release.title,
            save_to_db: false }, signal);
        if (!/^[a-f0-9]{40}$/i.test(result.hash || '')) throw new Error('TorrServer не вернул идентификатор раздачи');
        for (var attempt = 0; attempt < 40; attempt++) {
            var metadata = await post(url, { action: 'get', hash: result.hash }, signal, true);
            if (Array.isArray(metadata.file_stats) && metadata.file_stats.length) {
                var files = videoFiles(metadata);
                if (!files.length) throw new Error('В раздаче нет видеофайлов для загрузки');
                return { hash: result.hash.toLowerCase(), files: files };
            }
            await new Promise(function (done) { setTimeout(done, 1500); });
        }
        throw new Error('TorrServer не получил список файлов. Попробуй другую раздачу');
    }

    async function ticket(hash, file, signal) {
        var match = await post('/homecinema-download-ticket', {
            target: prefix + encodeURIComponent(file.name) + '?' + new URLSearchParams({
                hash: hash, index: file.index, size: file.size
            })
        }, signal);
        var url = new URL(match.url, location.origin);
        if (url.origin !== location.origin || !url.pathname.startsWith(prefix) ||
            !/^[a-f0-9]{40}$/.test(url.searchParams.get('hash') || '')) throw new Error('Недействительная ссылка загрузки');
        return url;
    }

    function handOff(url, file) {
        if (window.HomeCinemaNative && typeof window.HomeCinemaNative.postMessage === 'function') {
            var query = new URLSearchParams({ hash: url.searchParams.get('hash'),
                index: file.index, size: file.size, name: file.name });
            window.HomeCinemaNative.postMessage(JSON.stringify({ action: 'open',
                url: 'homecinema-download://file?' + query }));
            return;
        }

        var download = document.createElement('a');
        download.href = url.href;
        download.download = file.name;
        download.referrerPolicy = 'no-referrer';
        document.body.appendChild(download);
        download.click();
        download.remove();
    }

    async function download(hash, file, signal) {
        handOff(await ticket(hash, file, signal), file);
    }

    async function request(app, link, run) {
        if (pendingDownloads.has(link)) return;

        pendingDownloads.add(link);
        var controller = new AbortController();
        var limit = setTimeout(function () { controller.abort(); }, 65000);
        try {
            return await run(controller.signal);
        } catch (error) {
            var message = error.name === 'AbortError' ? 'Время ожидания файла истекло' : error.message;
            app.Noty.show('Не удалось начать загрузку · ' + message);
        } finally {
            clearTimeout(limit);
            pendingDownloads.delete(link);
        }
    }

    async function open(app, release) {
        var link = release.MagnetUri || release.Link;
        if (typeof link !== 'string' || !/^(?:magnet:\?|https?:\/\/)/i.test(link)) {
            app.Noty.show('У раздачи нет ссылки для загрузки');
            return;
        }

        var activity = app.Activity.active();
        var enabled = app.Controller.enabled().name;
        var result = await request(app, link, async function (signal) {
            app.Noty.show('Подготавливаем скачивание…');
            var resolved = await resolve(release, link, signal);
            if (resolved.files.length === 1) return download(resolved.hash, resolved.files[0], signal);
            return resolved;
        });
        if (!result || app.Activity.active() !== activity || app.Controller.enabled().name !== enabled) return;

        app.Select.show({
            title: 'Выберите файл для скачивания',
            items: result.files.map(function (file) {
                return { file: file, subtitle: app.Utils.bytesToSize(file.size) };
            }),
            onDraw: function (row, item) {
                var folder = item.file.path.slice(0, item.file.path.lastIndexOf('/') + 1);
                row.find('.selectbox-item__title').text(item.file.name);
                row.find('.selectbox-item__subtitle').text(folder ? item.subtitle + ' · ' + folder.slice(0, -1) : item.subtitle);
            },
            onSelect: function (item) {
                app.Controller.toggle(enabled);
                return request(app, link, function (signal) { return download(result.hash, item.file, signal); });
            },
            onBack: function () { app.Controller.toggle(enabled); }
        });
    }

    window.homecinemaOfflineFiles = { open: open };
}());
