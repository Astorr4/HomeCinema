"""Expose the offline file picker in the torrent release actions menu."""


def patch(source):
    before_send = """          Lampa.Listener.send('torrent', {
            type: 'onlong',
            element: element,
            item: item,
            menu: menu
          });"""
    handler = """            onSelect: function onSelect(a) {
              if (a.tomy) {"""
    if source.count(before_send) != 1 or source.count(handler) != 1:
        raise ValueError("Expected one torrent release actions menu")
    source = source.replace(before_send, """          if (window.homecinemaOfflineFiles && !element.homecinema_aio) {
            menu.unshift({ title: 'Скачать файл', homecinemaDownload: true });
          }
""" + before_send, 1)
    return source.replace(handler, """            onSelect: function onSelect(a) {
              if (a.homecinemaDownload) {
                Controller.toggle(enabled);
                window.homecinemaOfflineFiles.open(Lampa, element);
                return;
              }
              if (a.tomy) {""", 1)
