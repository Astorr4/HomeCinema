(function () {
    'use strict';

    var profile = null /* installation profile */;
    var origin = location.origin;
    var profileKey = 'homecinema_installation_id';
    var applyProfile = profile && localStorage.getItem(profileKey) !== profile.id;
    // Lampa's region check can replace the configured TMDB proxies with public mirrors.
    var settings = window.lampa_settings = window.lampa_settings || {};
    settings.geo = false;
    settings.disable_features = settings.disable_features || {};
    settings.disable_features.install_proxy = true;

    var defaults = {
        torrserver_url: origin + '/torrserver',
        torrserver_use_link: 'one',
        parser_use: 'true',
        parser_torrent_type: 'jackett',
        jackett_url: origin,
        parser_use_link: 'one',
        parse_timeout: '60',
        parse_in_search: 'true',
        proxy_tmdb: 'true',
        tmdb_proxy_api: origin + '/tmdb-api',
        tmdb_proxy_image: origin + '/tmdb-image',
        screensaver: 'false'
    };
    var managedPaths = {
        torrserver_url: /^\/torrserver\/?$/,
        jackett_url: /^\/parser\/?$/,
        tmdb_proxy_api: /^\/(?:tmdb-api|homecinema-tmdb)\/?$/,
        tmdb_proxy_image: /^\/(?:tmdb-image|homecinema-posters)\/?$/
    };

    function savedUrl(value) {
        try {
            return new URL(value.charAt(0) === '"' ? JSON.parse(value) : value, origin);
        } catch (_) {
            return null;
        }
    }

    window.homecinemaTorrentLink = function (link) {
        var target = typeof link === 'string' && savedUrl(link);
        if (target && (target.origin === origin || profile && target.origin === profile.origin) &&
            !target.search && !target.hash && /^\/parser\/catalog\/torrent\/[0-9a-f]{48}$/.test(target.pathname)) {
            return 'http://127.0.0.1:19091' + target.pathname;
        }
        return link;
    };
    if (window.homecinemaNative) {
        defaults.internal_torrclient = 'true';
        defaults.player = 'android';
        defaults.player_torrent = 'android';
    }
    Object.keys(defaults).forEach(function (name) {
        var saved = localStorage.getItem(name);
        var url = saved && managedPaths[name] && savedUrl(saved);
        var oldEndpoint = url && !url.search && !url.hash && url.href !== defaults[name] &&
            (managedPaths[name].test(url.pathname) ||
            (name === 'jackett_url' && profile && url.origin === profile.origin &&
                url.origin !== origin && url.pathname === '/'));
        if (applyProfile || saved === null || saved === '' || saved === '""' ||
            oldEndpoint) {
            localStorage.setItem(name, defaults[name]);
        }
    });
    if (applyProfile) localStorage.setItem(profileKey, profile.id);
}());
