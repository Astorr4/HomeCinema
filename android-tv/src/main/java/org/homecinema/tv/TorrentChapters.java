package org.homecinema.tv;

import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

record TorrentChapters(long startMs, long endMs, boolean estimated) {
    record Episode(String imdb, int season, int number) {
        static Episode parse(JSONObject data) {
            if (data == null) return null;
            String imdb = data.optString("imdb");
            int season = data.optInt("season");
            int number = data.optInt("number");
            if (!imdb.matches("tt[0-9]{7,10}") || season < 1 || season > 9999 || number < 1 || number > 9999) {
                return null;
            }
            return new Episode(imdb, season, number);
        }
    }

    static Uri endpoint(String origin, Uri playback, Object tag) {
        Uri torrent = TorrentPlaybackStats.endpoint(origin, playback);
        if (torrent == null) return null;
        Uri.Builder endpoint = Uri.parse(origin + "/homecinema-chapters").buildUpon()
                .appendQueryParameter("hash", torrent.getQueryParameter("link"))
                .appendQueryParameter("index", torrent.getQueryParameter("index"));
        if (tag instanceof Episode episode) {
            endpoint.appendQueryParameter("imdb_id", episode.imdb())
                    .appendQueryParameter("season", Integer.toString(episode.season()))
                    .appendQueryParameter("episode", Integer.toString(episode.number()));
        }
        return endpoint.build();
    }

    static List<TorrentChapters> fetch(Uri endpoint) {
        JSONObject data = TorrentPlaybackStats.fetchJson(endpoint, 22_000);
        return data == null ? Collections.emptyList() : parse(data);
    }

    static List<TorrentChapters> parse(JSONObject data) {
        JSONArray segments = data.optJSONArray("segments");
        if (segments == null) return Collections.emptyList();
        List<TorrentChapters> chapters = new ArrayList<>();
        for (int i = 0; i < Math.min(segments.length(), 128); i++) {
            JSONObject row = segments.optJSONObject(i);
            if (row == null) continue;
            double start = row.optDouble("start");
            double end = row.optDouble("end");
            if (Double.isFinite(start) && Double.isFinite(end) && start >= 0 && end > start) {
                chapters.add(new TorrentChapters(Math.round(start * 1000), Math.round(end * 1000),
                        row.optBoolean("estimated")));
            }
        }
        return chapters;
    }
}
