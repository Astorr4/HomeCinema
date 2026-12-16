(function () {
    'use strict';

    var profile = null /* installation profile */;
    var origin = location.origin;
    var profileKey = 'homecinema_installation_id';
    var applyProfile = profile && profile.origin === origin && localStorage.getItem(profileKey) !== profile.id;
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
    if (window.homecinemaNative) {
        defaults.internal_torrclient = 'true';
        defaults.player = 'android';
        defaults.player_torrent = 'android';
    }
    Object.keys(defaults).forEach(function (name) {
        var saved = localStorage.getItem(name);
        if (applyProfile || saved === null || saved === '' || saved === '""' ||
            (name === 'jackett_url' &&
                (saved === origin + '/parser' || saved === JSON.stringify(origin + '/parser')))) {
            localStorage.setItem(name, defaults[name]);
        }
    });
    if (applyProfile) localStorage.setItem(profileKey, profile.id);
}());
