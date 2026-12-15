"""Use TorrServer's direct stream for containers outside its HLS support."""

import argparse
from pathlib import Path


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one TorrServer integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    replace(
        "    if (gstWork()) return url$6() + '/gst/' + encodeURIComponent(hash) + '/master.m3u8?index=' + id + '&audio=0';",
        "    if (gstWork() && /\\.(?:mkv|webm)$/i.test(path)) {\n"
        "      return url$6() + '/gst/' + encodeURIComponent(hash) + '/master.m3u8?index=' + id + '&audio=0';\n"
        "    }",
    )
    replace(
        "  function originalTorrentStream(path, hash, id, action) {",
        "  function isTorrentHls(url) {\n"
        "    return String(url || '').indexOf(url$6() + '/gst/') === 0;\n"
        "  }\n\n"
        "  function torrentStatsUrl(data) {\n"
        "    if (isTorrentHls(data.url)) return url$6() + '/gst/' + encodeURIComponent(data.torrent_hash) + '/heartbeat';\n"
        "    return String(data.url || '').replace('&preload', '&stat').replace('&play', '&stat');\n"
        "  }\n\n"
        "  function originalTorrentStream(path, hash, id, action) {",
    )
    replace(
        "      var url = '';\n"
        "      if (Torserver.gstWork()) url = Torserver.url() + '/gst/' + player_data.torrent_hash + '/heartbeat';"
        "else url = player_data.url.replace('&preload', '&stat').replace('&play', '&stat');",
        "      var url = torrentStatsUrl(player_data);",
    )
    replace(
        "        if (Torserver.gstWork()) return pieces(data);",
        "        if (isTorrentHls(player_data.url)) return pieces(data);",
    )
    replace(
        "  function speedUrl(data) {\n"
        "    if (Torserver.gstWork()) return Torserver.url() + '/gst/' + data.torrent_hash + '/heartbeat';\n"
        "    return String(data.url || '').replace('&preload', '&stat').replace('&play', '&stat');\n"
        "  }\n\n",
        "",
    )
    replace("speed.net.silent(speedUrl(data),", "speed.net.silent(torrentStatsUrl(data),")
    replace(
        "    if (data.torrent_hash && Torserver.gstWork()) data.hls_manifest_timeout = 60000;",
        "    if (data.torrent_hash && isTorrentHls(data.url)) data.hls_manifest_timeout = 60000;",
    )
    return source


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    args.output.write_text(patch(args.original.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
