import { ALL_FORMATS, AudioBufferSink, Input, UrlSource } from 'mediabunny';
import { registerAc3Decoder } from '@mediabunny/ac3';
import { registerDtsDecoder } from '@mediabunny/dts';

registerAc3Decoder();
registerDtsDecoder();

const mime = {
    ac3: 'audio/mp4; codecs="ac-3"',
    eac3: 'audio/mp4; codecs="ec-3"',
    dts: 'audio/mp4; codecs="dtsc"',
    'dts-hd': 'audio/mp4; codecs="dtsh"'
};
const AudioContextClass = window.AudioContext || window.webkitAudioContext;
let context;
let current;

function originalStream(data) {
    if (!data?.torrent_hash || !data.url) return null;
    const url = new URL(data.url, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith('/torrserver/stream/')) return null;
    url.searchParams.delete('preload');
    url.searchParams.set('play', '');
    return url;
}

function stop() {
    if (current) current.dispose();
    current = null;
}

function soundtrack(video, url, panel) {
    const input = new Input({ formats: ALL_FORMATS, source: new UrlSource(url, {
        requestInit: { credentials: 'same-origin' },
        maxCacheSize: 24 * 1024 * 1024,
        parallelism: 1,
        getRetryDelay: attempts => attempts < 3 ? 0.5 * (attempts + 1) : null,
        handleUnhandledError: () => {}
    }) });
    const events = new AbortController();
    const gain = context.createGain();
    gain.connect(context.destination);
    const playing = new Set();
    let sink;
    let primary;
    let primaryFallback = false;
    let selected;
    let explicit = false;
    let mutedBeforeSwitch;
    let external = Boolean(panel?.externalActive());
    let items = [];
    let origin = 0;
    let run = 0;
    let running = false;
    let blocked = true;
    let disposed = false;

    function volume() {
        const muted = mutedBeforeSwitch ?? video.muted;
        gain.gain.value = muted ? 0 : video.volume;
    }

    function silence() {
        run++;
        running = false;
        playing.forEach(node => node.stop());
        playing.clear();
    }

    function suspend() {
        blocked = true;
        silence();
    }

    function resume() {
        blocked = false;
        pump();
    }

    function restoreNativeAudio() {
        if (mutedBeforeSwitch === undefined) return;
        video.muted = mutedBeforeSwitch;
        mutedBeforeSwitch = undefined;
    }

    function updateOutput() {
        silence();
        restoreNativeAudio();
        const replace = explicit && selected !== primary;
        const decode = replace || (selected === primary && primaryFallback);
        sink = !external && decode ? new AudioBufferSink(selected) : undefined;
        if (sink && replace) {
            mutedBeforeSwitch = video.muted;
            video.muted = true;
        }
        volume();
        if (!video.paused && video.readyState >= 3) resume();
    }

    function select(track) {
        if (disposed) return;
        selected = track;
        explicit = true;
        panel?.releaseExternal();
        unlock();
        updateOutput();
    }

    function setExternal(active) {
        if (disposed || external === active) return;
        external = active;
        updateOutput();
    }

    function dispose() {
        if (disposed) return;
        disposed = true;
        events.abort();
        silence();
        restoreNativeAudio();
        input.dispose();
        gain.disconnect();
    }

    async function pump() {
        if (!sink || running || blocked || disposed || video.paused || video.seeking || context.state !== 'running') return;
        running = true;
        const token = ++run;
        // AudioBuffer timestamps come from the original media, as does video.currentTime.
        const mediaStart = video.currentTime + 0.07 + origin;
        const speed = video.playbackRate;
        const valid = () => token === run && !disposed;
        let calibrated = false;
        let clockOffset = 0;
        try {
            for await (const { buffer, timestamp, duration } of sink.buffers(mediaStart)) {
                if (!valid()) break;
                const time = timestamp - origin;
                if (!calibrated) {
                    clockOffset = context.currentTime - video.currentTime / speed;
                    calibrated = true;
                }
                const at = clockOffset + time / speed;
                while (valid() && at - context.currentTime > 0.45) {
                    await new Promise(resolve => setTimeout(resolve, 70));
                }
                if (!valid()) break;
                const offset = Math.max(0, (context.currentTime - at) * speed);
                if (offset >= duration || offset >= buffer.duration) continue;
                const node = context.createBufferSource();
                node.buffer = buffer;
                node.playbackRate.value = speed;
                node.connect(gain);
                playing.add(node);
                node.onended = () => { playing.delete(node); node.disconnect(); };
                node.start(Math.max(at, context.currentTime), offset);
            }
        } catch (error) {
            if (valid()) {
                console.warn('HomeCinema audio decoder:', error.message);
                primaryFallback = false;
                selected = primary;
                explicit = false;
                updateOutput();
                for (const item of items) item.selected = item.enabled;
            }
        } finally {
            if (valid()) running = false;
        }
    }

    function listen(target, event, handler) {
        target.addEventListener(event, handler, { signal: events.signal });
    }

    listen(video, 'playing', resume);
    listen(video, 'pause', suspend);
    listen(video, 'waiting', suspend);
    listen(video, 'seeking', suspend);
    listen(video, 'seeked', () => { if (!video.paused && video.readyState >= 3) resume(); });
    listen(video, 'ratechange', () => { silence(); pump(); });
    listen(video, 'volumechange', volume);
    listen(video, 'ended', suspend);
    listen(video, 'timeupdate', () => {
        if (primaryFallback && video.webkitAudioDecodedByteCount > 0) {
            primaryFallback = false;
            if (selected === primary) updateOutput();
        }
    });
    listen(context, 'statechange', pump);
    const unlock = () => { if (context.state === 'suspended') context.resume().catch(() => {}); };
    listen(document, 'pointerdown', unlock);
    listen(document, 'keydown', unlock);
    volume();
    unlock();

    async function prepare() {
        try {
            primary = selected = await input.getPrimaryAudioTrack();
            if (disposed) return;
            if (!primary) {
                dispose();
                return;
            }
            const codec = await primary.getCodec();
            primaryFallback = Boolean(mime[codec] && !video.webkitAudioDecodedByteCount &&
                !(video.webkitAudioDecodedByteCount === undefined && video.canPlayType(mime[codec])) &&
                await primary.canDecode() && !video.webkitAudioDecodedByteCount);
            origin = await input.getFirstTimestamp();
            if (disposed) return;
            updateOutput();
            if (!panel || panel.keepNative || video.audioTracks?.length) {
                if (!primaryFallback) dispose();
                return;
            }

            const tracks = await input.getAudioTracks();
            const rows = await Promise.all(tracks.map(async track => {
                if (track !== primary && !await track.canDecode()) return null;
                const [language, label, codec, channels] = await Promise.all([
                    track.getLanguageCode(), track.getName(), track.getCodec(), track.getNumberOfChannels()
                ]);
                const localized = language && language !== 'und' ? panel.languageName(language) : '';
                const title = panel.trackText(label || '');
                return {
                    language: panel.trackText(localized),
                    name: title,
                    label: localized ? title : '',
                    extra: { fourCC: codec?.toUpperCase(), channels },
                    ignore_translate: true,
                    selected: track === selected && !external,
                    get enabled() { return track === selected && !external; },
                    set enabled(value) { if (value) select(track); }
                };
            }));
            if (disposed || video.audioTracks?.length) return;
            items = rows.filter(Boolean);
            if (items.length) panel.showTracks(items);
        } catch (error) {
            if (!disposed) console.warn('HomeCinema audio decoder:', error.message);
            dispose();
        }
    }

    prepare();
    return { dispose, setExternal };
}

window.homecinemaBrowserAudio = {
    attach(data, video, panel) {
        stop();
        const url = originalStream(data);
        if (!AudioContextClass || !url || !(video instanceof HTMLVideoElement)) return;
        context ||= new AudioContextClass();
        current = soundtrack(video, url, panel);
    },
    setExternal(active) {
        current?.setExternal(active);
    }
};

window.Lampa.Player.listener.follow('destroy', stop);
window.Lampa.PlayerVideo.listener.follow('destroy', stop);
