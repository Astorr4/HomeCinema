"""Use the HomeCinema section order until the viewer saves a custom menu."""


def patch(source):
    initialization = """  function init$1q(list) {
    menu$4 = list;
    observe$3();
  }"""
    immediate = initialization.replace("    observe$3();", "    update$h();\n    observe$3();", 1)
    if source.count(initialization) == 1:
        source = source.replace(initialization, immediate, 1)
    elif source.count(immediate) != 1:
        raise ValueError("Expected one main menu editor initialization")

    original = """  function update$h() {
    order();
    hide$4();
  }"""
    replacement = """  function update$h() {
    if (!Array.isArray(Storage.get('menu_hide', 'null'))) {
      var actions = ['main', 'catalog', 'history', 'favorite', 'myperson', 'relise', 'subscribes', 'timetable'];
      var entries = menu$4.find('.menu__item');
      entries.each(function () {
        var item = $(this);
        item.toggleClass('hidden', actions.indexOf(item.attr('data-action')) < 0);
      });
      var defaultOrder = actions.concat(['movie', 'cartoon']);
      for (var index = defaultOrder.length - 1; index >= 0; index--) {
        entries.filter('[data-action="' + defaultOrder[index] + '"]').prependTo(menu$4);
      }
      return;
    }
    order();
    hide$4();
  }"""
    if source.count(original) == 1:
        return source.replace(original, replacement, 1)
    if source.count(replacement) == 1:
        return source
    previous = replacement.replace("defaultOrder", "order")
    for candidate in (previous, previous.replace("!Array.isArray(Storage.get('menu_hide', 'null'))",
                                                 "Storage.get('menu_hide', 'null') === null", 1)):
        if source.count(candidate) == 1:
            return source.replace(candidate, replacement, 1)
    raise ValueError("Expected one main menu editor update")
