const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, 'homecinema-catalog.js'), 'utf8');

function catalog(fetch, window = {}, globals = {}) {
    vm.runInNewContext(source, { window, fetch, URLSearchParams, AbortController, ...globals });
    return window.homecinemaCatalog;
}

test('shows fast results, merges matching sources, keeps distinct files, and reports a failed indexer', async () => {
    const waiting = new Map();
    const app = catalog(url => new Promise(resolve => {
        waiting.set(new URL(url, 'https://example.test').searchParams.get('hc_pass'), resolve);
    }));
    const hash = 'a'.repeat(40);
    const common = { InfoHash: hash, Title: 'Example Show', Peers: 0 };
    const updates = [];
    const done = new Promise(resolve => {
        app.searchReleases('Example Show',
            { id: 123, imdb_id: 'tt1234567', name: 'Example Show' }, { season: 2, episode: 3 },
            new AbortController().signal, (rows, pending, sources) => {
                updates.push({ rows: Array.from(rows, row => ({ ...row })), pending, sources: { ...sources } });
                if (!pending) resolve();
            });
    });
    waiting.get('primary')({ ok: true, json: async () => ({ Results: [{
        ...common, Tracker: 'First', Seeders: 3, homecinema_id: hash + ':1',
        homecinema_aio: 'ticket', homecinema_quality: '1080p',
    }] }) });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(updates[0].pending, 2);
    assert.equal(updates[0].rows.length, 1);
    waiting.get('alternate')({ ok: true, json: async () => ({ Results: [
        { ...common, Tracker: 'Second', Seeders: 8, homecinema_id: hash + ':1' },
        { ...common, Tracker: 'Second', Seeders: 1, homecinema_id: hash + ':2', homecinema_quality: '720p' },
    ] }) });
    waiting.get('indexers')({ ok: true, json: async () => ({
        Results: [], homecinema_sources: { jackett: false },
    }) });
    await done;
    const last = updates.at(-1);
    assert.deepEqual(last.rows.map(row => row.homecinema_quality), ['1080p', '720p']);
    assert.equal(last.rows[0].Tracker, 'First, Second');
    assert.equal(last.rows[0].Seeders, 8);
    assert.equal(last.sources.jackett, false);
});

test('resolves a lookup to only its server-issued episode choices', async () => {
    const lookup = 'a'.repeat(48);
    const choices = [
        { name: 'S01E03.1080p.mkv', ticket: 'b'.repeat(48), size: 1024 },
        { name: 'S01E03.720p.mp4', ticket: 'c'.repeat(48), size: 512 },
    ];
    let response = { files: choices };
    const app = catalog(async url => {
        assert.equal(url, '/homecinema-aio/episode/' + lookup);
        return { ok: true, json: async () => response };
    });
    const release = { homecinema_episode_lookup: lookup };
    const signal = new AbortController().signal;
    assert.deepEqual(await app.episodeOptions(release, signal), choices);
    response = { files: [] };
    assert.equal((await app.episodeOptions(release, signal)).length, 0);
    response = { files: [{ name: 'S01E03.mkv', ticket: 'invalid' }] };
    await assert.rejects(app.episodeOptions(release, signal), /Invalid episode file list/);
});

test('chooses same-player compatibility for unsupported video and keeps track indices', () => {
    const app = catalog(async () => {});
    const release = { homecinema_aio: 'fixture', duration: 80, ffprobe: [
        { codec_type: 'video', codec_name: 'mpeg4' },
        { codec_type: 'audio', codec_name: 'ac3', tags: { language_iso: 'en' } },
        { codec_type: 'audio', codec_name: 'dts', tags: { language_iso: 'ru' } },
        { codec_type: 'subtitle', codec_name: 'hdmv_pgs_subtitle' },
        { codec_type: 'subtitle', codec_name: 'subrip', tags: { language_iso: 'ru' } },
    ] };
    const playback = app.prepareAioPlayback(release, 'en', 'lang:ru', null, () => 'probably');
    assert.equal(playback.mode, 'compatible');
    assert.equal(playback.selected, 1);
    assert.match(playback.url(24.5, 1), /audio=1&start=24\.500&mode=compatible$/);
    assert.equal(playback.subtitles[0].url, '/homecinema-aio/subtitle/fixture?track=1');
    release.ffprobe[0].codec_name = 'h264';
    release.ffprobe[0].pix_fmt = 'yuv420p';
    assert.equal(app.prepareAioPlayback(release, 'en', null, null, () => 'probably').mode, 'copy');
    release.ffprobe[0].pix_fmt = 'yuv422p10le';
    assert.equal(app.prepareAioPlayback(release, 'en', null, null, () => 'probably').mode, 'compatible');
    assert.equal(app.prepareAioPlayback({}, 'en', null, null, () => 'probably').selected, 0);
});

test('shows compact audio and video badges, then replaces hints with checked tracks', async () => {
    const app = catalog(async () => ({ ok: true, json: async () => ({
        homecinema_audio_verified: true, ffprobe: [
        { codec_type: 'video', width: 3840, height: 1600 },
        {
            codec_type: 'audio', codec_name: 'dts', profile: 'DTS-HD MA', channel_layout: '5.1(side)',
            tags: { language_iso: 'ru', title: 'Дубляж' },
        }, { codec_type: 'audio', codec_name: 'eac3', channels: 6, profile: 'Dolby Digital Plus + Dolby Atmos',
            tags: { language_iso: 'en' } },
        { codec_type: 'subtitle', tags: { language_iso: 'en' } }],
    }) }));
    const release = { homecinema_aio: 'ticket', homecinema_quality: '4K', homecinema_languages: ['en'],
        homecinema_audio_tags: ['AAC'] };
    assert.match(app.releaseBadges(release).find(badge => badge.value === 'AAC').detail, /по описанию/);
    assert.equal(app.audioMatch(release, 'original', 'en'), true);
    assert.equal(await app.readAioTracks(release, new AbortController().signal), true);
    const badges = app.releaseBadges(release);
    assert.deepEqual(Array.from(badges, badge => badge.value),
        ['4K', '3840×1600', '5.1', 'RUS — Дубляж · DTS-HD MA 5.1', 'ENG · E-AC-3 Atmos 5.1', 'ENG']);
    assert.match(badges[3].detail, /По файлу.*Дубляж.*DTS-HD MA.*5\.1/);
    assert.equal(badges[5].media, 'subtitle');
    assert.equal(app.audioMatch(release, 'ru', 'en'), true);
    assert.equal(app.audioMatch(release, 'original', 'en'), true);
});

test('limits automatic reads to visible cards and redraws a card replaced during a read', async () => {
    let update;
    const app = catalog(async () => {}, {}, {
        IntersectionObserver: class {
            constructor(callback) { update = callback; }
            observe() {}
            unobserve() {}
            disconnect() {}
        },
    });
    const controller = new AbortController();
    const observer = app.observeReleaseAudio(controller.signal);
    const cards = Array.from({ length: 3 }, () => ({ isConnected: true }));
    const releases = cards.map((_, index) => ({ homecinema_aio: String(index) }));
    const readers = new Map();
    cards.forEach((card, index) => observer.watch(card, releases[index], () => new Promise(resolve => {
        readers.set(index, () => {
            releases[index].homecinema_audio_verified = true;
            resolve();
        });
    }), () => {}));
    update(cards.map(target => ({ target, isIntersecting: true })));
    assert.deepEqual([...readers.keys()], [0, 1]);
    cards[0].isConnected = false;
    let redrawn = false;
    observer.watch({ isConnected: true }, releases[0], () => assert.fail('Read already pending'), () => { redrawn = true; });
    readers.get(0)();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(redrawn, true);
    assert.deepEqual([...readers.keys()], [0, 1, 2]);
    controller.abort();
});

test('offers a title-only release search when the catalog has no card', async () => {
    const app = catalog(async () => ({ ok: true, json: async () => ({ results: [] }) }));
    let activity;
    const source = app.source({
        Request: function () {
            this.timeout = () => {};
            this.clear = () => {};
            this.native = (url, complete) => complete({ results: [] });
        },
        TMDB: { key: () => 'fixture', api: endpoint => endpoint },
        Activity: { push: entry => { activity = entry; } },
    }, () => assert.fail('Expected the release screen'));
    const sections = await new Promise(resolve => source.search({ query: 'Unindexed%20film' }, resolve));
    const card = sections[0].results[0];
    assert.equal(card.title, 'Unindexed film');
    source.onSelect({ element: card }, () => {});
    assert.equal(activity.component, 'torrents');
    assert.equal(activity.movie.hc_direct_search, true);
});

test('hands a resolved magnet to the Android torrent bridge', async () => {
    const magnet = 'magnet:?xt=urn:btih:' + 'b'.repeat(40);
    const ticket = '/parser/catalog/torrent/' + '1'.repeat(48);
    const launches = [];
    const app = catalog(async url => {
        assert.equal(url, ticket + '?hc_open=1');
        return { ok: true, json: async () => ({ magnet }) };
    }, { AndroidJS: { openTorrentLink: link => launches.push(link) } });
    await app.openTorrentLink(ticket, new AbortController().signal);
    assert.deepEqual(launches, [magnet]);
});
