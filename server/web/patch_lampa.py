"""Apply the HomeCinema catalog integration to the deployed Lampa bundle."""

import argparse
from pathlib import Path

from patch_torrent_playback import patch as patch_playback
from patch_torrent_actions import patch as patch_torrent_actions
from patch_torrent_episodes import patch as patch_torrent_episodes
from patch_navigation import patch as patch_navigation
from patch_voice_search import patch as patch_voice
from patch_library import patch as patch_library
from patch_trailer_button import patch as patch_trailer_button
from patch_watch_torrents import patch as patch_watch_torrents
from patch_extension_store import patch as patch_extension_store
from patch_torrserver_health import patch as patch_torrserver_health
from patch_release_filter_order import patch as patch_release_filter_order
from patch_release_download import patch as patch_release_download


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one Lampa integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    replace(
        "    var base = Utils$1.protocol() + 'api.themoviedb.org/3/' + url;\n"
        "    return Storage.field('proxy_tmdb') && Storage.field('tmdb_proxy_api') ? proxy('tmdb_proxy_api') + '/' + base : base;",
        "    return window.location.origin + '/homecinema-tmdb/' + url.replace(/^\\/+/, '');",
    )
    replace(
        """    TMDB$1.image = function (url) {
      var base = Utils$1.protocol() + 'image.tmdb.org/' + url;
      return Utils$1.addUrlComponent(filter(Storage.field('proxy_tmdb') ? Utils$1.protocol() + IMG.current() + url : base), 'email=' + encodeURIComponent(email()));
    };

    TMDB$1.api = function (url) {
      var base = Utils$1.protocol() + 'api.themoviedb.org/3/' + url;
      return Utils$1.addUrlComponent(filter(Storage.field('proxy_tmdb') ? Utils$1.protocol() + tmdb_proxy.path_api + url : base), 'email=' + encodeURIComponent(email()));
    };""",
        """    TMDB$1.image = image;
    TMDB$1.api = api$2;""",
    )
    replace(
        "get$c(params.method + '/' + params.id + '?append_to_response=content_ratings,release_dates,"
        "external_ids,keywords,alternative_titles,images&include_image_language=",
        "get$c(params.method + '/' + params.id + '?append_to_response=content_ratings,release_dates,"
        "external_ids,keywords,alternative_titles,translations,images&include_image_language=",
    )
    replace(
        "              search: card.original_name || card.original_title || card.name || card.title,",
        "              search: card.name || card.title || card.original_name || card.original_title,",
    )
    replace(
        "        params.from_search ? null : params.movie, {",
        "        params.from_search && !(params.movie && params.movie.hc_direct_search) ? null : params.movie, {",
    )
    replace(
        "    var links = parserLinks(type);",
        "    var links = parserLinks(type).map(function (link) {\n"
        "      link.url = link.url.trim().replace(/\\/+$/, '');\n"
        "      return link;\n"
        "    });",
    )
    replace(
        "    if (Storage.field('parser_torrent_type') == 'jackett') {\n"
        "      var links = selectParserLinks('jackett');",
        "    var parserType = Storage.field('parser_torrent_type');\n"
        "    var usesIndexer = parserType === 'jackett' || parserType === 'prowlarr';\n"
        "    var links = usesIndexer ? selectParserLinks(parserType) : [];\n"
        "    var directSearch = params.movie && params.movie.hc_direct_search;\n"
        "    if (window.homecinemaCatalog && (directSearch || (usesIndexer && !links.length))) {\n"
        "      return jackett(params, location.origin + '/parser', '', 0, complete, error, params.homecinema_progress);\n"
        "    }\n\n"
        "    if (parserType === 'jackett') {",
    )
    replace(
        "    } else if (Storage.field('parser_torrent_type') == 'prowlarr') {\n"
        "      var _links = selectParserLinks('prowlarr');",
        "    } else if (parserType === 'prowlarr') {\n"
        "      var _links = links;",
    )
    replace(
        "      var genres = params.movie.genres.map(function (a) {",
        "      var genres = (params.movie.genres || []).map(function (a) {",
    )
    replace(
        "    source(params).full(params, oncomplete, onerror);",
        "    if (params.source === 'anilist' && params.card && params.card.homecinema_anilist) {\n"
        "      return oncomplete({ movie: params.card });\n"
        "    }\n"
        "    source(params).full(params, oncomplete, onerror);",
    )
    replace(
        "        this.card.vote_average == 0 && this.html.find('.rate--tmdb').addClass('hide');",
        "        this.card.vote_average == 0 && this.html.find('.rate--tmdb').addClass('hide');\n"
        "        if (this.card.source === 'anilist') this.html.find('.rate--tmdb .source--name').text('AniList');",
    )
    replace(
        "    var source_name = 'search_' + source.title.toLowerCase();",
        "    var source_name = 'search_' + (source.cacheKey || source.title.toLowerCase());",
    )
    source = patch_library(patch_navigation(patch_torrent_episodes(patch_torrent_actions(
        patch_voice(patch_playback(source))
    ))))
    source = patch_extension_store(patch_watch_torrents(patch_trailer_button(source)))
    source = patch_torrserver_health(source)
    source = patch_release_filter_order(source)
    return patch_release_download(source)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    args.output.write_text(patch(args.original.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
