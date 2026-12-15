"""Open the native torrent results from the main Watch button."""


def patch(source):
    watch = """      play.unbind().on('hover:enter', function (e) {
        _this2.emit('watch', {});"""
    direct = """      play.unbind().on('hover:enter', function (e) {
        var torrent = _this2.html.find('.buttons--container > .view--torrent').not('.hide');
        if (torrent.length) torrent.trigger('hover:enter');
        else _this2.emit('watch', {});"""
    if source.count(watch) != 1:
        raise ValueError("Expected one main Watch button action")
    return source.replace(watch, direct, 1)
