"""Start torrent results with release rows instead of the history banner."""


def patch(source):
    history_row = "        scroll.append(history.render(true));\n"
    if source.count(history_row) != 1:
        raise ValueError("Expected one torrent results history row")
    return source.replace(history_row, "", 1)
