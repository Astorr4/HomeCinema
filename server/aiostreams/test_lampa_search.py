from contextlib import closing
import http.client
from http.server import ThreadingHTTPServer
import json
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from urllib.error import URLError

import lampa
from lampa_catalog import Catalog
from lampa_metadata import episode_files, extract_metadata, release_key, video_files


HASH = "a" * 40
STREAM = lampa.ORIGIN + "/api/v1/engine/stream/fixture"


class ReleaseSearchTest(unittest.TestCase):
    def setUp(self):
        self.bridge = lampa.Bridge({"uuid": "fixture", "encryptedPassword": "fixture"})

    def test_primary_alternate_and_raw_torrent(self):
        calls = []

        def stream_response(url, timeout, headers):
            calls.append(urlsplit(url).path.split("/")[-1])
            if "tt1234567" in url:
                return {"streams": []}
            return {"streams": [
                {"infoHash": HASH, "fileIdx": 1, "title": "Show.720p.WEB-DL.RUS.AAC"},
                {"url": STREAM, "infoHash": HASH, "fileIdx": 2, "streamData": {
                    "filename": "Show.1080p.mkv",
                    "parsedFile": {"audioTags": ["DTS-HD MA"], "languages": ["French", "Original"]},
                    "service": {"cached": True},
                }},
            ]}

        args = {"hc_imdb": ["tt1234567"], "hc_tmdb": ["123"], "hc_media": ["tv"],
                "hc_season": ["2"], "hc_episode": ["3"]}
        with patch.object(lampa, "json_request", stream_response):
            self.assertEqual(self.bridge.search(args, "primary")["Results"], [])
            rows = self.bridge.search(args, "alternate")["Results"]
        self.assertEqual(calls, ["tt1234567:2:3.json", "tmdb:123:2:3.json"])
        self.assertEqual([row["homecinema_id"] for row in rows], [HASH + ":2", HASH + ":1"])
        self.assertEqual(rows[0]["homecinema_languages"], ["fr", "original"])
        self.assertEqual(rows[0]["homecinema_audio_tags"], ["DTS-HD MA"])
        self.assertIsNotNone(rows[0]["homecinema_aio"])
        self.assertIsNone(rows[1]["homecinema_aio"])
        self.assertEqual(rows[1]["homecinema_link"], "magnet:?xt=urn:btih:" + HASH)

    def test_title_only_requests_indexers_and_validates_links(self):
        def indexer_response(url, timeout):
            query = parse_qs(urlsplit(url).query)
            self.assertEqual(query["Query"], ["Редкий фильм"])
            self.assertEqual(query["hc_alias"], ["Rare Film", "Other title"])
            self.assertEqual(query["hc_listing"], ["1"])
            return {
                "Results": [
                    {"Title": "Редкий фильм.720p.CAM.RUS.AAC2.0", "Tracker": "Example",
                     "MagnetUri": "magnet:?xt=urn:btih:" + HASH},
                    {"Title": "Untrusted", "Link": "https://example.test/torrent"},
                ],
                "homecinema_sources": {"prowlarr": True, "jackett": False},
            }

        args = {"Query": ["Редкий фильм"], "hc_alias": ["Rare Film", "Other title"]}
        with patch.object(lampa, "json_request", indexer_response):
            result = self.bridge.search(args, "indexers")
        self.assertEqual(result["homecinema_sources"], {"prowlarr": True, "jackett": False})
        row, = result["Results"]
        self.assertEqual(row["homecinema_quality"], "720p")
        self.assertEqual(row["homecinema_release_type"], "CAM")
        self.assertEqual(row["homecinema_languages"], ["ru"])
        self.assertEqual(row["homecinema_audio_tags"], ["AAC", "2.0"])

    def test_adapter_serves_partial_source_status(self):
        with patch.object(lampa, "json_request", side_effect=TimeoutError):
            with ThreadingHTTPServer(("127.0.0.1", 0), lampa.Handler) as server:
                server.bridge = self.bridge
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    with closing(http.client.HTTPConnection(*server.server_address, timeout=2)) as connection:
                        connection.request("GET", "/parser/api/v2.0/indexers/all/results?hc_imdb=tt1234567")
                        response = connection.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(json.load(response),
                                         {"Results": [], "homecinema_sources": {"AIOStreams · IMDb": False}})
                finally:
                    server.shutdown()
                    thread.join()

    def test_lampa_parser_works_without_an_aiostreams_profile(self):
        body = {"Results": [{"Title": "Fixture", "MagnetUri": "magnet:?xt=urn:btih:" + HASH}]}
        with patch.object(lampa, "json_request", return_value=body) as request:
            with ThreadingHTTPServer(("127.0.0.1", 0), lampa.Handler) as server:
                server.bridge = lampa.Bridge({})
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    with closing(http.client.HTTPConnection(*server.server_address, timeout=2)) as connection:
                        connection.request("GET", "/parser/api/v2.0/indexers/all/results?Query=Fixture")
                        response = connection.getresponse()
                        self.assertEqual(response.status, 200)
                        self.assertEqual(json.load(response), body)
                    forwarded = request.call_args.args[0]
                    self.assertTrue(forwarded.startswith(lampa.INDEXERS))
                    self.assertEqual(parse_qs(urlsplit(forwarded).query),
                                     {"Query": ["Fixture"], "hc_unified": ["1"], "hc_listing": ["1"]})
                finally:
                    server.shutdown()
                    thread.join()

    def test_probe_preserves_detailed_audio_fields(self):
        result = extract_metadata({"streams": [
            {"codec_type": "audio", "codec_name": "dts", "profile": "DTS-HD MA",
             "channels": 6, "channel_layout": "5.1(side)", "tags": {"language": "rus", "title": "Дубляж"}},
        ]})
        track, = result["ffprobe"]
        self.assertEqual(track["channel_layout"], "5.1(side)")
        self.assertEqual(track["profile"], "DTS-HD MA")
        self.assertEqual(track["tags"], {"language": "rus", "title": "Дубляж"})

    def test_episode_match_handles_ranges_seasons_and_anime(self):
        names = [
            "Show/Season 1/03.mkv", "Show/Season 2/03.mkv", "Show/S01E02-E04.mkv",
            "Show/S01E02.S02E03.mkv", "Show/S01E01E02E03.mkv", "Show/sample/S01E03.mkv",
            "Show/S00E03.mkv", "Show/S01E30.mkv", "Show/[Group] Show - 03 [1080p].mkv",
        ]
        files = video_files({"file_stats": [
            {"path": name, "id": index, "length": 1024} for index, name in enumerate(names, 1)
        ]})
        release = {"Title": "Show S01–S02"}
        self.assertEqual({f["id"] for f in episode_files(files, (1, 3), release)}, {1, 3, 5})
        self.assertEqual({f["id"] for f in episode_files(files, (0, 3), release)}, {7})
        self.assertEqual(episode_files(files, (1, 8), release), [])
        anime = {"Title": "Show", "homecinema_anime": True}
        self.assertIn(9, {f["id"] for f in episode_files(files, (1, 3), anime)})
        self.assertNotIn(9, {f["id"] for f in episode_files(files, (2, 3), anime)})

    def test_release_file_options_and_stream_tickets(self):
        link = "magnet:?xt=urn:btih:" + HASH
        lookup = lampa.EpisodeRequest((1, 3), "Show S01", False, link, None, "")
        torrent = {"hash": HASH, "file_stats": [
            {"path": "Show/S01E03.1080p.mkv", "id": 5, "length": 14},
            {"path": "Show/S01E03.720p.mp4", "id": 2, "length": 7},
            {"path": "Show/S01E07.mkv", "id": 1, "length": 99},
        ]}
        with patch.object(lampa, "json_request", return_value=torrent) as upstream:
            files = self.bridge.episode_options(lookup)
            self.assertEqual([entry["size"] for entry in files], [14, 7])
            self.assertEqual(self.bridge.episode_options(lampa.EpisodeRequest(
                (1, 8), lookup.title, False, link, None, "")), [])
        self.assertEqual(upstream.call_args.args[2], {"action": "add", "link": link, "save_to_db": False})
        ticket = files[0]["ticket"]
        lookup_token = self.bridge.add_ticket(lookup)
        with ThreadingHTTPServer(("127.0.0.1", 0), lampa.Handler) as server:
            server.bridge = self.bridge
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                with closing(http.client.HTTPConnection(*server.server_address, timeout=2)) as connection:
                    connection.request("GET", "/homecinema-aio/native/" + ticket)
                    response = connection.getresponse()
                    path = urlsplit(json.load(response)["url"]).path
                    connection.request("HEAD", path)
                    response = connection.getresponse()
                    self.assertEqual(response.getheader("X-Accel-Redirect"),
                                     f"/_homecinema-episode-stream/episode.mkv?link={HASH}&index=5&play=")
                    response.read()
                    connection.request("GET", "/homecinema-aio/native/" + lookup_token)
                    response = connection.getresponse()
                    self.assertEqual(response.status, 404)
                    response.read()
            finally:
                server.shutdown()
                thread.join()

    def test_labeled_standalone_aio_episode_uses_its_stream(self):
        filename = "Show.S01E03.mkv"
        stream = self.bridge.add_ticket((STREAM, filename, True))
        lookup = lampa.EpisodeRequest((1, 3), filename, False, "", stream, filename)
        self.assertEqual(self.bridge.episode_options(lookup), [{"name": filename, "size": None, "ticket": stream}])
        with self.assertRaises(lampa.MediaUnavailable):
            self.bridge.episode_options(lampa.EpisodeRequest((1, 4), filename, False, "", stream, filename))
        with self.assertRaises(lampa.MediaUnavailable):
            self.bridge.episode_options(lampa.EpisodeRequest(
                (1, 3), filename, False, "", stream, "Show.S01E03.sample.mkv",
            ))

    def test_jacred_connection_failure_backs_off_across_search_titles(self):
        requests = []

        def disconnected(url, *_args, **_kwargs):
            requests.append(url)
            raise URLError(ConnectionRefusedError())

        catalog = Catalog(disconnected, "https://jacred.test", "", "", extract_metadata, release_key)
        self.assertEqual(catalog.upstream("jacred", "First"), (False, []))
        self.assertEqual(catalog.upstream("jacred", "Second"), (False, []))
        self.assertEqual(len(requests), 1)

    def test_player_copies_compatible_video_and_encodes_other_codecs(self):
        self.assertEqual(lampa.video_output_args({"codec_name": "h264"}, "copy"), ["-c:v", "copy", "-tag:v", "avc1"])
        self.assertIn("libx264", lampa.video_output_args({"codec_name": "mpeg4"}, "auto"))
        hdr = lampa.video_output_args({"codec_name": "hevc", "color_transfer": "smpte2084"}, "compatible")
        self.assertIn("libx264", hdr)
        self.assertIn("tonemap=mobius", hdr[1])
        self.assertNotIn("tonemap", lampa.video_output_args({"codec_name": "mpeg4"}, "compatible")[1])

    def test_embedded_subtitles_keep_timestamps_and_escape_markup(self):
        text = b"WEBVTT\n\n00:03.200 --> 00:04.500\n<strong>Test & values</strong>\n"
        result = lampa.plain_subtitles(text).decode()
        self.assertIn("00:03.200 --> 00:04.500", result)
        self.assertIn("&lt;strong&gt;Test &amp; values&lt;/strong&gt;", result)

    def test_movie_release_with_only_torrent_link_offers_video_files(self):
        link = "magnet:?xt=urn:btih:" + HASH
        row, = self.bridge.attach_episodes([{"Title": "Film", "homecinema_link": link}], {})
        lookup = self.bridge.ticket(row["homecinema_episode_lookup"])
        with patch.object(lampa, "json_request", return_value={"hash": HASH, "file_stats": [
            {"path": "Film.avi", "id": 8, "length": 4096},
            {"path": "Film.sample.avi", "id": 9, "length": 50},
        ]}):
            file, = self.bridge.episode_options(lookup)
        self.assertEqual(file["name"], "Film.avi")
        self.assertIn("index=8", self.bridge.ticket(file["ticket"])[0])


if __name__ == "__main__":
    unittest.main()
