(function () {
    'use strict';
    if (window.rating_plugin) return;
    window.rating_plugin = true;

    Lampa.Listener.follow('full', function (event) {
        if (event.type !== 'complite' || !event.data || !event.data.movie) return;
        var movie = event.data.movie;
        var root = event.object.activity.render();
        function show(selector, value) {
            var rating = Number(value);
            if (rating > 0 && rating <= 10) {
                root.find(selector).removeClass('hide').find('> div').first().text(rating.toFixed(1));
            }
        }
        show('.rate--imdb', movie.imdb_rating || movie.ratingImdb);
        show('.rate--kp', movie.kp_rating || movie.ratingKinopoisk);
    });
}());
