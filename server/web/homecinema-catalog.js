(function () {
    'use strict';

    var context = new Map();
    var russianTitle = /[А-Яа-яЁё]/;
    var genericAudio = /^(?:rus(?:sian)?|ru|рус(?:ский|ская)?|язык|озвучка|перевод|дубляж|многоголосый|без|названия|неизвестно|audio|sound(?:handler)?|track|default|stereo|surround|aac|e?ac3|dts|hd|ma|flac|mp3|truehd|dolby|digital|atmos|dub|mvo|dvo|vo|\d+)$/i;

    function text(value, limit) {
        return typeof value === 'string' ? value.replace(/[<>&\x00-\x1f\u202a-\u202e\u2066-\u2069]/g, ' ').trim().slice(0, limit || 240) : '';
    }

    function isRatedRussianTitle(card) {
        if (!russianTitle.test(text(card.name || card.title)) || !Number.isFinite(card.vote_average)) return false;
        var displayedRating = Number(card.vote_average.toFixed(1));
        return displayedRating > 0 && displayedRating < 10;
    }

    function fold(value) {
        return text(value).normalize('NFKC').toLowerCase().replace(/ё/g, 'е').replace(/эй/g, 'ей')
            .replace(/[\s()[\]{}"«».,:;!?/\\_‐–—+-]+/g, ' ').trim();
    }

    function variants(query) {
        return Array.from(new Set([query, query.replace(/эй/gi, function (match) {
            return match === 'Эй' ? 'Ей' : 'ей';
        }).replace(/ё/g, 'е').replace(/Ё/g, 'Е')]));
    }

    function strings(names) {
        var seen = new Set();
        return names.map(function (name) { return text(name); }).filter(function (name) {
            var key = name.toLowerCase();
            if (!key || seen.has(key)) return false;
            seen.add(key);
            return true;
        }).slice(0, 10);
    }

    function idOf(card) {
        var provider = card.source === 'anilist' || card.hc_direct_search ? card.source : 'tmdb';
        return provider + ':' + (card.name ? 'tv' : 'movie') + ':' + card.id;
    }

    function remember(card) {
        context.delete(idOf(card));
        context.set(idOf(card), card.hc_aliases || []);
        if (context.size > 200) context.delete(context.keys().next().value);
    }

    function augment(query, movie, scope) {
        var params = new URLSearchParams({ Query: text(query), hc_unified: '1', hc_voices: '1' });
        if (!movie) return params;
        var isTv = movie.media_type === 'tv' || !!(movie.name || movie.original_name || movie.number_of_seasons);
        var original = text(movie.original_title || movie.original_name);
        if (!movie.hc_direct_search) {
            params.set('is_serial', isTv ? '2' : '1');
            if (movie.id) params.set('hc_media', isTv ? 'tv' : 'movie');
        }
        params.set('title', text(movie.title || movie.name));
        params.set('title_original', original);
        params.set('hc_original', text(movie.original_language, 8));
        var imdb = movie.imdb_id || (movie.external_ids || {}).imdb_id;
        if (/^tt[0-9]{5,12}$/.test(imdb || '')) params.set('hc_imdb', imdb);
        if (/^[1-9][0-9]{0,9}$/.test(movie.id) && movie.source !== 'anilist' && !movie.hc_direct_search) {
            params.set('hc_tmdb', movie.id);
        }
        if (Number.isInteger(movie.homecinema_anilist)) params.set('hc_anilist', movie.homecinema_anilist);
        params.set('year', text(movie.release_date || movie.first_air_date, 10).slice(0, 4));
        var alternatives = movie.alternative_titles || {};
        var titles = (alternatives.results || alternatives.titles || []).map(function (entry) {
            return entry.title || entry.name;
        });
        var translations = (movie.translations && movie.translations.translations || [])
            .filter(function (entry) { return entry.data && ['ru', 'en'].indexOf(entry.iso_639_1) >= 0; })
            .map(function (entry) { return entry.data.name || entry.data.title; });
        var aliases = strings(translations.concat(movie.hc_aliases || [], context.get(idOf(movie)) || [], titles));
        var genres = movie.genre_ids || (movie.genres || []).map(function (genre) { return genre.id; });
        if (movie.homecinema_anilist || (genres.indexOf(16) >= 0 && ['ja', 'zh', 'ko'].indexOf(movie.original_language) >= 0)) {
            params.set('hc_anime', '1');
        }
        aliases.slice(0, 7).forEach(function (name) { params.append('hc_alias', name); });
        if (scope && Number.isInteger(scope.season)) params.set('hc_season', String(scope.season));
        if (scope && Number.isInteger(scope.episode)) params.set('hc_episode', String(scope.episode));
        return params;
    }

    function request(url, signal) {
        return fetch(url, { signal: signal, credentials: 'same-origin' }).then(function (response) {
            if (!response.ok) throw new Error('HTTP ' + response.status);
            return response.json();
        });
    }

    function withImdbId(movie, scope, apiKey, signal) {
        var params = augment('', movie, scope);
        if (params.has('hc_imdb') || !params.has('hc_tmdb') || !params.has('hc_media')) return Promise.resolve(movie);
        var path = '/homecinema-tmdb/' + params.get('hc_media') + '/' + params.get('hc_tmdb') +
            '/external_ids?api_key=' + encodeURIComponent(apiKey);
        return request(path, signal).then(function (ids) {
            return /^tt[0-9]{5,12}$/.test(ids.imdb_id || '')
                ? Object.assign({}, movie, { imdb_id: ids.imdb_id }) : movie;
        }).catch(function () { return movie; });
    }

    var languageNames = typeof Intl !== 'undefined' && typeof Intl.DisplayNames === 'function'
        ? new Intl.DisplayNames(['ru'], { type: 'language' }) : null;

    function audioLanguage(code) {
        if (code === 'original') return 'Оригинал';
        return /^[a-z]{2,3}$/.test(code || '') ? (languageNames ? languageNames.of(code) : code.toUpperCase()) : '';
    }

    var audioCodecs = {
        aac: 'AAC', ac3: 'Dolby Digital', eac3: 'Dolby Digital Plus', dts: 'DTS',
        truehd: 'Dolby TrueHD', flac: 'FLAC', opus: 'Opus', vorbis: 'Vorbis', mp3: 'MP3',
    };

    function releaseTracks(release) {
        return release.homecinema_audio_verified ? release.ffprobe || [] : release.homecinema_indexed_tracks || [];
    }

    function releaseLanguages(release) {
        if (!release.homecinema_audio_verified) return release.homecinema_languages || [];
        return releaseTracks(release).filter(function (track) { return track.codec_type === 'audio'; })
            .map(function (track) { return (track.tags || {}).language_iso; }).filter(Boolean);
    }

    function audioMatch(release, selection, original) {
        if (selection === 'all') return true;
        var codes = releaseLanguages(release);
        if (selection === 'unknown') return codes.length === 0;
        if (selection === 'original') return codes.includes('original') || Boolean(original && codes.includes(original));
        return codes.includes(selection);
    }

    function releaseBadges(release) {
        var tracks = releaseTracks(release);
        var found = new Map();
        var provenance = release.homecinema_audio_verified ? 'По файлу' : tracks.length ? 'По данным источника' : 'По описанию';
        var shortLanguage = { ru: 'RUS', en: 'ENG', uk: 'UKR', ja: 'JPN', fr: 'FRA', de: 'DEU', es: 'SPA' };
        function short(code) { return shortLanguage[code] || (code === 'original' ? 'Оригинал' : String(code || '').toUpperCase()); }
        function add(media, value, detail) {
            if (value) found.set(media + ':' + value, { media: media, value: value, detail: detail || value });
        }
        var quality = release.homecinema_quality;
        add('resolution', { '720p': 'HD', '1080p': 'FHD', '1080i': 'FHD', '1440p': 'QHD' }[quality] || quality, quality);
        var video = tracks.find(function (track) { return track.codec_type === 'video' && !track.attached_pic; });
        if (video && video.width && video.height) add('video', video.width + '×' + video.height, provenance);
        var audio = tracks.filter(function (track) { return track.codec_type === 'audio'; });
        audio.forEach(function (track, index) {
            var tags = track.tags || {};
            var profile = track.profile || '';
            var codec = /^DTS|Dolby Atmos/i.test(profile) ? profile
                : audioCodecs[track.codec_name] || text(track.codec_name, 24).toUpperCase();
            var layout = text(track.channel_layout, 32).replace(/\(.*\)/, '');
            layout = { stereo: '2.0', mono: '1.0' }[layout] || layout;
            if (!layout && track.channels > 0) layout = { 1: '1.0', 2: '2.0', 6: '5.1', 8: '7.1' }[track.channels] || track.channels + ' кан.';
            add('channels', layout, provenance);
            var title = text(tags.title, 100);
            var name = [short(tags.language_iso), title].filter(Boolean).join(' — ') || 'Дорожка ' + (index + 1);
            var badgeCodec = { ac3: 'AC-3', eac3: 'E-AC-3', truehd: 'TrueHD' }[track.codec_name] || codec;
            if (/Dolby Atmos/i.test(profile) && ['eac3', 'truehd'].includes(track.codec_name)) badgeCodec += ' Atmos';
            var label = [name, [badgeCodec, layout].filter(Boolean).join(' ')].filter(Boolean).join(' · ');
            var detail = [provenance, 'Дорожка ' + (index + 1), audioLanguage(tags.language_iso), title, codec, layout]
                .filter(Boolean).join(' · ');
            add('audio', found.has('audio:' + label) ? label + ' №' + (index + 1) : label, detail);
        });
        if (!audio.length && !release.homecinema_audio_verified) {
            releaseLanguages(release).forEach(function (code) { add('audio', short(code), 'Язык по описанию'); });
            (release.homecinema_audio_tags || []).forEach(function (value) {
                add(/^\d\.\d$/.test(value) ? 'channels' : 'audio', value, 'Аудио по описанию');
            });
        }
        tracks.filter(function (track) { return track.codec_type === 'subtitle'; }).forEach(function (track) {
            var lang = (track.tags || {}).language_iso;
            if (lang) add('subtitle', short(lang), 'Субтитры · ' + provenance);
        });
        var order = ['resolution', 'video', 'channels', 'audio', 'subtitle'];
        return Array.from(found.values()).sort(function (a, b) { return order.indexOf(a.media) - order.indexOf(b.media); });
    }

    function observeReleaseAudio(signal) {
        var visible = new Set();
        var cards = new WeakMap();
        var attempts = new Set();
        var active = new Map();
        var observer = typeof IntersectionObserver === 'function' && new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
                if (entry.isIntersecting) visible.add(entry.target);
                else visible.delete(entry.target);
            });
            drain();
        });

        function reset() {
            if (observer) observer.disconnect();
            visible.clear();
        }

        function drain() {
            if (signal.aborted || attempts.size >= 8) return;
            for (var card of visible) {
                if (active.size >= 2 || attempts.size >= 8) break;
                visible.delete(card);
                observer.unobserve(card);
                var entry = cards.get(card);
                if (!card.isConnected || attempts.has(entry.ticket)) continue;
                attempts.add(entry.ticket);
                let ticket = entry.ticket;
                var read = entry.read();
                active.set(ticket, read);
                read.finally(function () {
                    active.delete(ticket);
                    drain();
                });
            }
        }

        signal.addEventListener('abort', reset, { once: true });
        return {
            reset: reset,
            watch: function (card, release, read, redraw) {
                if (!observer || signal.aborted) return;
                var ticket = release.homecinema_aio;
                var inProgress = active.get(ticket);
                if (inProgress) {
                    inProgress.then(function () {
                        if (!signal.aborted && card.isConnected && release.homecinema_audio_verified) redraw();
                    });
                    return;
                }
                if (attempts.size >= 8 || attempts.has(ticket)) return;
                cards.set(card, { ticket: ticket, read: read });
                observer.observe(card);
            }
        };
    }

    function qualityRank(quality) {
        return quality === '8K' ? 4320 : quality === '4K' ? 2160 : parseInt(quality, 10) || 0;
    }

    function mergeReleases(batches, original) {
        var releases = new Map();
        var rows = batches.flat();
        var filesByTorrent = new Map();
        function titleKey(row) { return row.InfoHash + '|' + fold(row.Title); }
        rows.forEach(function (row) {
            if (!row.InfoHash || row.homecinema_id === row.InfoHash) return;
            var group = filesByTorrent.get(titleKey(row)) || new Set();
            group.add(row.homecinema_id);
            filesByTorrent.set(titleKey(row), group);
        });
        rows.forEach(function (row) {
            var key = row.homecinema_id;
            var files = row.InfoHash && filesByTorrent.get(titleKey(row));
            if (key === row.InfoHash && files && files.size === 1) key = files.values().next().value;
            var previous = releases.get(key);
            if (!previous) {
                releases.set(key, row);
                return;
            }
            var useIncoming = Number(Boolean(row.homecinema_ready)) * 2 + Number(Boolean(row.homecinema_aio))
                > Number(Boolean(previous.homecinema_ready)) * 2 + Number(Boolean(previous.homecinema_aio));
            var best = useIncoming ? row : previous;
            var other = useIncoming ? previous : row;
            Object.assign(best, {
                Seeders: best.Seeders == null && other.Seeders == null ? null : Math.max(best.Seeders || 0, other.Seeders || 0),
                Peers: best.Peers == null && other.Peers == null ? null : Math.max(best.Peers || 0, other.Peers || 0),
                PublishDate: best.PublishDate && !best.PublishDate.startsWith('1970-01-01')
                    ? best.PublishDate : other.PublishDate || best.PublishDate,
                Size: best.Size || other.Size,
                media_bitrate: best.media_bitrate || other.media_bitrate,
                Tracker: Array.from(new Set([best.Tracker, other.Tracker].join(',').split(',').map(function (s) {
                    return s.trim();
                }).filter(Boolean))).join(', '),
                homecinema_link: best.homecinema_link && best.homecinema_link !== 'magnet:?xt=urn:btih:' + best.InfoHash
                    ? best.homecinema_link : other.homecinema_link || best.homecinema_link,
                homecinema_episode_lookup: best.homecinema_episode_lookup || other.homecinema_episode_lookup,
                homecinema_quality: best.homecinema_quality || other.homecinema_quality,
                homecinema_release_type: best.homecinema_release_type || other.homecinema_release_type,
                homecinema_languages: Array.from(new Set((best.homecinema_languages || []).concat(other.homecinema_languages || []))),
                homecinema_audio_tags: Array.from(new Set((best.homecinema_audio_tags || []).concat(other.homecinema_audio_tags || []))),
                homecinema_indexed_tracks: (best.homecinema_indexed_tracks || []).length
                    ? best.homecinema_indexed_tracks : other.homecinema_indexed_tracks
            });
            if (!best.homecinema_audio_verified && other.homecinema_audio_verified) {
                best.homecinema_audio_verified = true;
                best.ffprobe = other.ffprobe;
                best.duration = other.duration;
                best.media_bitrate = other.media_bitrate || best.media_bitrate;
                best.homecinema_quality = other.homecinema_quality || best.homecinema_quality;
            }
            releases.set(key, best);
        });
        function preferred(row) {
            return (row.homecinema_languages || []).some(function (code) {
                return code === 'ru' || code === 'original' || code === original;
            });
        }
        return Array.from(releases.values()).sort(function (a, b) {
            return Number(Boolean(b.homecinema_ready)) - Number(Boolean(a.homecinema_ready))
                || Number(Boolean(b.homecinema_aio)) - Number(Boolean(a.homecinema_aio))
                || Number(preferred(b)) - Number(preferred(a))
                || qualityRank(b.homecinema_quality) - qualityRank(a.homecinema_quality)
                || (b.Seeders || 0) - (a.Seeders || 0);
        });
    }

    function searchReleases(query, movie, scope, signal, update) {
        var params = augment(query, movie, scope);
        var passes = ['primary', 'alternate', 'indexers'];
        if (['hc_imdb', 'hc_tmdb', 'hc_anilist'].filter(function (key) { return params.has(key); }).length < 2) {
            passes = params.has('hc_imdb') || params.has('hc_tmdb') || params.has('hc_anilist')
                ? ['primary', 'indexers'] : ['indexers'];
        }
        var batches = passes.map(function () { return []; });
        var sources = {};
        var pending = passes.length;
        var names = { primary: 'AIOStreams', alternate: 'Дополнительные ID', indexers: 'Индексаторы' };
        passes.forEach(function (pass, index) {
            var queryParams = new URLSearchParams(params);
            queryParams.set('hc_pass', pass);
            request('/parser/api/v2.0/indexers/all/results?' + queryParams, signal).then(function (response) {
                if (!Array.isArray(response.Results)) throw new Error('Invalid release list');
                batches[index] = response.Results;
                Object.assign(sources, response.homecinema_sources || { [names[pass]]: true });
            }).catch(function () {
                sources[names[pass]] = false;
            }).finally(function () {
                pending -= 1;
                if (!signal.aborted) update(mergeReleases(batches, params.get('hc_original')), pending, sources);
            });
        });
    }

    function voiceStudios(knownVoices) {
        return knownVoices ? Array.from(knownVoices.values(), function (name) {
            return { name: name, key: ' ' + fold(name) + ' ' };
        }) : [];
    }

    function trackVoice(track, original, studios) {
        var tags = track.tags || {};
        var name = text(tags.title, 100).replace(/^(?:rus(?:sian)?|русский)\s*[-–:|/]\s*/i, '');
        var language = text(tags.language_iso || tags.language, 12).toLowerCase();
        if (language === 'eng') language = 'en';
        if (language === 'rus') language = 'ru';
        if (!language || /^(?:und|mul|zxx)$/.test(language)) {
            if (/^(?:eng|english|английский)$/i.test(name)) language = 'en';
            else if (/^(?:ru|rus|russian|русский)$/i.test(name)) language = 'ru';
            else language = '';
        }
        if (/commentary|комментарии/i.test(name)) return null;

        var key = fold(name);
        if (language === 'ru' &&
            /^(?:(?:mvo|dvo|dub|пм|лм|дб) )?(?:hdrezka|hd rezka|хдрезка|хд резка)(?: studio| студия)?(?: 18)?$/i.test(key)) {
            var rezka = /18\s*\+/.test(name) ? 'HDRezka 18+' : 'HDRezka';
            return { key: fold(rezka), name: rezka };
        }
        if (language === original && language) {
            return { key: 'original', name: language === 'en' ? 'Английская дорожка' : 'Оригинальная дорожка' };
        }
        if (key && /[a-zа-я]{2}/i.test(key) &&
            !/^(?:eng|english|английский|hdr(?:\s*\d+)?)$/i.test(key) &&
            !key.split(' ').every(function (word) { return genericAudio.test(word); })) {
            var studio = studios.find(function (item) { return (' ' + key + ' ').indexOf(item.key) !== -1; });
            return { key: studio ? fold(studio.name) : key, name: studio ? studio.name : name };
        }
        if (language === 'ru') return { key: 'lang:ru', name: 'Русская дорожка' };
        if (language === 'en') return { key: 'lang:en', name: 'Английская дорожка' };
        if (/^[a-z]{2,3}$/.test(language)) {
            return { key: 'lang:' + language, name: languageNames ? languageNames.of(language) : language.toUpperCase() };
        }
        return null;
    }

    var pendingTracks = new WeakMap();

    function readAioTracks(release, signal, forPlayback) {
        var path = '/homecinema-aio/tracks/' + release.homecinema_aio + (forPlayback ? '?playback=1' : '');
        if (release.homecinema_audio_verified) return Promise.resolve(true);
        var pending = pendingTracks.get(release);
        if (pending) {
            if (!forPlayback || pending.forPlayback) return pending.result;
            return pending.result.then(function (verified) {
                return verified || (!signal.aborted && readAioTracks(release, signal, true));
            });
        }
        var result = request(path, signal).then(function (metadata) {
            if (!metadata || !metadata.homecinema_audio_verified) return false;
            if (!metadata.homecinema_quality) delete metadata.homecinema_quality;
            Object.assign(release, metadata);
            return true;
        }).catch(function () { return false; }).finally(function () { pendingTracks.delete(release); });
        pendingTracks.set(release, { result: result, forPlayback: forPlayback });
        return result;
    }

    async function openTorrentLink(link, signal) {
        var magnet = /^magnet:\?xt=urn:btih:(?:[a-f0-9]{40}|[a-z2-7]{32})(?:&|$)/i;
        if (!magnet.test(link || '')) {
            if (!/^\/parser\/catalog\/torrent\/[0-9a-f]{48}$/.test(link || '')) throw new Error('Invalid torrent link');
            var result = await request(link + '?hc_open=1', signal);
            if (signal.aborted) return;
            if (result.download === true) {
                if (window.AndroidJS && window.AndroidJS.openBrowser) {
                    window.AndroidJS.openBrowser(window.location.origin + link);
                } else {
                    window.location.assign(link);
                }
                return;
            }
            link = result.magnet;
        }
        if (signal.aborted) return;
        if (!magnet.test(link || '')) throw new Error('Torrent unavailable');
        if (window.AndroidJS && window.AndroidJS.openTorrentLink) window.AndroidJS.openTorrentLink(link);
        else window.location.assign(link);
    }

    function episodeOptions(release, signal) {
        var lookup = release.homecinema_episode_lookup;
        if (!/^[0-9a-f]{48}$/.test(lookup || '')) return Promise.reject(new Error('Episode lookup unavailable'));
        return request('/homecinema-aio/episode/' + lookup, signal).then(function (response) {
            if (!Array.isArray(response.files) || response.files.some(function (file) {
                return !file || typeof file.name !== 'string' || !/^[0-9a-f]{48}$/.test(file.ticket || '');
            })) throw new Error('Invalid episode file list');
            return response.files;
        });
    }

    function aioAudioOptions(release, original, knownVoices) {
        var studios = voiceStudios(knownVoices);
        return (release.ffprobe || []).filter(function (stream) {
            return stream.codec_type === 'audio';
        }).map(function (track, index) {
            var voice = trackVoice(track, original, studios);
            return {
                index: index,
                key: voice ? voice.key : '',
                label: voice ? voice.name : text((track.tags || {}).title, 100) || 'Дорожка ' + (index + 1)
            };
        });
    }

    function browserVideoCodec(video) {
        if (!video) return '';
        var pixel = video.pix_fmt || '';
        if (video.codec_name === 'h264' && (!pixel || /^(yuv420p|yuvj420p)$/.test(pixel))) return 'avc1.640028';
        var highDepth = /10/.test(pixel) || /10/.test(video.profile || '') || video.bits_per_raw_sample === 10;
        if (pixel && !/^(?:yuv420p|yuvj420p|yuv420p10le)$/.test(pixel)) return '';
        if (video.codec_name === 'hevc') return highDepth ? 'hvc1.2.4.L153.B0' : 'hvc1.1.6.L120.B0';
        if (video.codec_name === 'av1') return highDepth ? 'av01.0.08M.10' : 'av01.0.08M.08';
        if (video.codec_name === 'vp9') return highDepth ? 'vp09.02.10.10' : 'vp09.00.10.08';
        return '';
    }

    function prepareAioPlayback(release, original, voice, knownVoices, canPlayType) {
        var tracks = aioAudioOptions(release, original, knownVoices);
        var streams = release.ffprobe || [];
        var video = streams.find(function (stream) {
            return stream.codec_type === 'video' && !stream.attached_pic;
        });
        var codec = browserVideoCodec(video);
        var testCodec = canPlayType || function (type) { return document.createElement('video').canPlayType(type); };
        var mode = codec && testCodec('video/mp4; codecs="' + codec + ', mp4a.40.2"') ? 'copy' : 'compatible';
        var subtitleIndex = 0;
        var subtitles = [];
        streams.forEach(function (stream) {
            if (stream.codec_type !== 'subtitle') return;
            var index = subtitleIndex++;
            if (!['subrip', 'ass', 'ssa', 'webvtt', 'mov_text', 'text'].includes(stream.codec_name)) return;
            var tags = stream.tags || {};
            subtitles.push({
                label: text(tags.title, 100) || audioLanguage(tags.language_iso) || 'Субтитры ' + (index + 1),
                language: tags.language_iso,
                url: '/homecinema-aio/subtitle/' + release.homecinema_aio + '?track=' + index,
            });
        });
        return {
            offset: 0,
            duration: release.duration,
            tracks: tracks,
            subtitles: subtitles,
            mode: mode,
            selected: (tracks.find(function (track) { return track.key === voice; }) || tracks[0] || { index: 0 }).index,
            url: function (start, audio) {
                return '/homecinema-aio/compatible/' + release.homecinema_aio + '?audio=' + audio +
                    '&start=' + start.toFixed(3) + '&mode=' + this.mode;
            }
        };
    }

    function seasonEpisodes(movie, season, apiKey, signal) {
        if (movie.source === 'anilist' && season === 1) {
            return Promise.resolve(Array.from({ length: movie.number_of_episodes || 0 }, function (_, index) {
                return { episode_number: index + 1 };
            }));
        }
        var endpoint = '/homecinema-tmdb/tv/' + encodeURIComponent(movie.id) +
            '/season/' + encodeURIComponent(season) + '?language=ru&api_key=' + encodeURIComponent(apiKey);
        return request(endpoint, signal).then(function (data) {
            return (data.episodes || []).filter(function (episode) {
                return Number.isInteger(episode.episode_number) && episode.episode_number > 0;
            });
        });
    }

    function fromTmdb(row, provider) {
        var kind = row.media_type || (row.name ? 'tv' : 'movie');
        if ((kind !== 'movie' && kind !== 'tv') || !Number.isInteger(row.id) || row.adult) return null;
        var card = Object.assign({}, row, { source: provider, media_type: kind });
        if (kind === 'tv') {
            card.name = text(row.name);
            card.original_name = text(row.original_name || row.name);
            if (!card.name) return null;
        } else {
            card.title = text(row.title);
            card.original_title = text(row.original_title || row.title);
            if (!card.title) return null;
        }
        card.hc_aliases = strings([card.title, card.name, card.original_title, card.original_name]);
        card.overview = text(card.overview, 1000);
        return card;
    }

    function animeCard(row) {
        var movie = row.format === 'movie';
        var card = {
            id: 'anilist_' + row.id, source: 'anilist', media_type: movie ? 'movie' : 'tv',
            homecinema_anilist: row.id, hc_aliases: strings(row.aliases || []),
            img: row.poster, overview: row.overview, runtime: row.duration,
            vote_average: row.rating || 0,
            original_language: row.language, genre_ids: [16],
            genres: [{ id: 16, name: 'Анимация' }]
        };
        if (movie) {
            card.title = card.original_title = row.name;
            card.release_date = row.date;
        } else {
            card.name = card.original_name = row.name;
            card.first_air_date = row.date;
            card.number_of_seasons = 1;
            card.number_of_episodes = row.episodes;
        }
        return card;
    }

    function merge(cards, anime) {
        var map = new Map();
        cards.filter(Boolean).forEach(function (card) {
            var previous = map.get(idOf(card));
            if (!previous) {
                map.set(idOf(card), card);
                return;
            }
            previous.hc_aliases = strings(previous.hc_aliases.concat(card.hc_aliases));
            var title = card.media_type === 'tv' ? 'name' : 'title';
            if (!russianTitle.test(previous[title]) && russianTitle.test(card[title])) {
                previous[title] = card[title];
            }
            ['poster_path', 'backdrop_path', 'overview', 'vote_average'].forEach(function (field) {
                if (!previous[field] && card[field]) previous[field] = card[field];
            });
        });
        (anime || []).forEach(function (row) {
            var own = animeCard(row);
            var tmdb = row.tmdb && row.tmdb.id ? map.get('tmdb:' + row.tmdb.media_type + ':' + row.tmdb.id) : null;
            if (!tmdb && row.date) {
                var candidates = Array.from(map.values()).filter(function (card) {
                    return card.source !== 'anilist' && card.media_type === own.media_type
                        && (card.genre_ids || []).indexOf(16) >= 0
                        && String(card.first_air_date || card.release_date || '').slice(0, 4) === row.date.slice(0, 4)
                        && own.hc_aliases.some(function (alias) { return card.hc_aliases.some(function (title) { return fold(title) === fold(alias); }); });
                });
                if (candidates.length === 1) tmdb = candidates[0];
            }
            if (tmdb) {
                tmdb.hc_aliases = strings(tmdb.hc_aliases.concat(own.hc_aliases));
                tmdb.homecinema_anilist = row.id;
            } else map.set(idOf(own), own);
        });
        return Array.from(map.values());
    }

    function match(card, query) {
        return card.hc_aliases.some(function (alias) { return fold(alias) === fold(query); }) ? 2 :
            card.hc_aliases.some(function (alias) { return fold(alias).indexOf(fold(query)) >= 0; }) ? 1 : 0;
    }

    function source(app, openCard) {
        var generation = 0;
        var network = new app.Request();
        var abort;

        function cancel() {
            generation++;
            if (abort) abort.abort();
            network.clear();
        }

        function tmdb(query, lang) {
            return new Promise(function (resolve) {
                var params = new URLSearchParams({
                    api_key: app.TMDB.key(), query: query, language: lang, include_adult: 'false', page: '1'
                });
                network.timeout(8000);
                network.native(app.TMDB.api('search/multi?' + params.toString()), function (data) {
                    resolve((data.results || []).map(function (row) { return fromTmdb(row, 'tmdb'); }));
                }, function () { resolve([]); });
            });
        }

        function ani(query, signal) {
            return request('/parser/catalog/anilist?' + new URLSearchParams({ query: query }), signal)
                .then(function (data) { return data.results || []; }, function () { return []; });
        }

        return {
            title: 'Каталог',
            cacheKey: 'homecinema-catalog-v7',
            params: { save: true, minimum: 2 },
            search: function (params, complete) {
                cancel();
                var version = generation;
                var query = text(decodeURIComponent(params.query), 160);
                abort = new AbortController();
                var signal = abort.signal;
                var looksLocal = russianTitle.test(query);
                var primary = tmdb(query, 'ru-RU');
                var searches = [primary].concat(variants(query).slice(1).map(function (name) { return tmdb(name, 'ru-RU'); }));
                searches.push(tmdb(query, 'en-US'));
                var animeSearch = ani(query, signal);
                function show(cards) {
                    if (version !== generation) return;
                    cards.sort(function (a, b) { return match(b, query) - match(a, query); });
                    var visible = cards.slice(0, 36);
                    var sections = visible.length ? [{ title: 'Фильмы, сериалы и аниме', results: visible, total_pages: 1 }] : [];
                    if (query) {
                        sections.push({
                            title: 'Поиск раздач по названию',
                            results: [{
                                id: 'homecinema-torrent-search', title: query, original_title: query,
                                source: 'homecinema', hc_direct_search: true,
                            }],
                            total_pages: 1,
                        });
                    }
                    complete(sections);
                }
                function isAnime(card) {
                    return card && (card.genre_ids || []).indexOf(16) >= 0 &&
                        ['ja', 'zh', 'ko'].indexOf(card.original_language) >= 0;
                }
                primary.then(function (cards) {
                    if (version !== generation) return null;
                    if (cards.some(function (card) { return card && !isAnime(card) && match(card, query) === 2; })) {
                        abort.abort();
                        network.clear();
                        show(merge(cards, []));
                        return null;
                    }
                    return Promise.all([Promise.all(searches), animeSearch]);
                }).then(function (responses) {
                    if (!responses || version !== generation) return null;
                    var cards = [].concat.apply([], responses[0]);
                    var anime = responses[1];
                    var related = cards.find(isAnime);
                    var alternate = related && (related.original_name || related.original_title);
                    if (anime.length || !looksLocal || !alternate) return [cards, anime];
                    return ani(alternate, signal).then(function (more) { return [cards, more]; });
                }).then(function (response) {
                    if (!response || version !== generation) return;
                    show(merge(response[0], response[1]));
                }, function () { show([]); });
            },
            onCancel: cancel,
            onSelect: function (params, close) {
                if (params.element.hc_direct_search) {
                    close();
                    app.Activity.push({
                        component: 'torrents', url: '', title: 'Раздачи', search: params.element.title,
                        movie: params.element, page: 1,
                    });
                    return;
                }
                remember(params.element);
                close();
                openCard(params.element);
            }
        };
    }

    window.homecinemaCatalog = {
        source: source,
        augment: augment,
        searchReleases: searchReleases,
        releaseBadges: releaseBadges,
        observeReleaseAudio: observeReleaseAudio,
        audioMatch: audioMatch,
        qualityRank: qualityRank,
        openTorrentLink: openTorrentLink,
        episodeOptions: episodeOptions,
        readAioTracks: readAioTracks,
        withImdbId: withImdbId,
        prepareAioPlayback: prepareAioPlayback,
        seasonEpisodes: seasonEpisodes,
        isRatedRussianTitle: isRatedRussianTitle
    };
}());
