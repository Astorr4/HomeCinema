(function () {
    'use strict';

    var defaults = {
        torrserver_url: location.origin + '/torrserver',
        torrserver_use_link: 'one',
        parser_use: 'true',
        parser_torrent_type: 'jackett',
        jackett_url: location.origin,
        parser_use_link: 'one',
        parse_timeout: '60',
        parse_in_search: 'true',
        proxy_tmdb: 'true',
        tmdb_proxy_api: location.origin + '/tmdb-api',
        tmdb_proxy_image: location.origin + '/tmdb-image',
        screensaver: 'false'
    };
    if (window.homecinemaNative) {
        defaults.internal_torrclient = 'true';
        defaults.player = 'android';
        defaults.player_torrent = 'android';
    }
    Object.keys(defaults).forEach(function (name) {
        var saved = localStorage.getItem(name);
        if (saved === null || saved === '' || saved === '""' ||
            (name === 'jackett_url' &&
                (saved === location.origin + '/parser' || saved === JSON.stringify(location.origin + '/parser')))) {
            localStorage.setItem(name, defaults[name]);
        }
    });
}());
