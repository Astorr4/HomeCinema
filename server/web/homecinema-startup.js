(function () {
    'use strict';

    var defaults = {
        torrserver_url: location.origin + '/torrserver',
        torrserver_use_link: 'one',
        parser_use: 'true',
        parser_torrent_type: 'jackett',
        jackett_url: location.origin + '/parser',
        parser_use_link: 'one',
        parse_timeout: '60'
    };
    if (window.homecinemaNative) {
        defaults.internal_torrclient = 'true';
        defaults.player = 'android';
        defaults.player_torrent = 'android';
    }
    Object.keys(defaults).forEach(function (name) {
        if (localStorage.getItem(name) === null) localStorage.setItem(name, defaults[name]);
    });
}());
