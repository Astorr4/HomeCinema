(function () {
    'use strict';
    if (window.rating_plugin) return;
    window.rating_plugin = true;
    var pending = new WeakMap();

    Lampa.Listener.follow('full', function (event) {
        if (event.type !== 'complite' || !event.data || !event.data.movie) return;
        var movie = event.data.movie;
        var root = event.object.activity.render();
        var card = root[0];
        if (!card) return;
        var request = {};
        pending.set(card, request);

        function show(selector, value) {
            var rating = Number(value);
            if (!(rating > 0 && rating <= 10)) return false;
            root.find(selector).removeClass('hide').children('div').first().text(rating.toFixed(1));
            return true;
        }
        var rating = movie.rating || {};
        var imdbShown = show('.rate--imdb', rating.imdb || movie.imdb_rating || movie.ratingImdb);
        var kpShown = show('.rate--kp', rating.kp || movie.kp_rating || movie.ratingKinopoisk);
        if (imdbShown && kpShown) return;

        var external = movie.external_ids || {};
        var imdb = movie.imdb_id || external.imdb_id;
        var query;
        if (/^tt[0-9]{5,12}$/.test(imdb || '')) {
            query = 'imdb=' + imdb;
        } else if ((movie.source || event.object.source || 'tmdb') === 'tmdb' &&
                   /^[1-9][0-9]{0,9}$/.test(String(movie.id))) {
            var kind = movie.media_type === 'tv' || (movie.name && !movie.title) ? 'tv' : 'movie';
            query = 'tmdb=' + movie.id + '&kind=' + kind;
        }
        if (!query) return;
        fetch('/homecinema-ratings?' + query).then(function (response) {
            return response.ok ? response.json() : {};
        }).then(function (rated) {
            if (pending.get(card) !== request) return;
            if (!imdbShown) show('.rate--imdb', rated.imdb);
            if (!kpShown) show('.rate--kp', rated.kp);
        }).catch(function () {});
    });
}());
