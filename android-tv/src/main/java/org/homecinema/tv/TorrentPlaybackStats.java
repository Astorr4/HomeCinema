package org.homecinema.tv;

import android.net.Uri;
import android.webkit.CookieManager;

import org.homecinema.ServerOrigin;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.List;

record TorrentPlaybackStats(int activePeers, int totalPeers, double bytesPerSecond) {
    private static final String STREAM = "/torrserver/stream";
    private static final int MAX_BYTES = 256 * 1024;

    static Uri endpoint(String origin, Uri playback) {
        if (!ServerOrigin.matches(origin, playback)) return null;
        String path = playback.getEncodedPath();
        if (path == null || !(path.equals(STREAM) || path.startsWith(STREAM + "/"))) return null;
        List<String> links = playback.getQueryParameters("link");
        List<String> indexes = playback.getQueryParameters("index");
        if (links.size() != 1 || !links.get(0).matches("[a-fA-F0-9]{40}")
                || indexes.size() != 1 || !indexes.get(0).matches("[0-9]{1,9}")) return null;
        return Uri.parse(origin + STREAM).buildUpon()
                .appendQueryParameter("link", links.get(0))
                .appendQueryParameter("index", indexes.get(0))
                .appendQueryParameter("stat", "1")
                .build();
    }

    static TorrentPlaybackStats fetch(Uri endpoint) {
        JSONObject data = fetchJson(endpoint, 3_000);
        return data == null ? null : parse(data);
    }

    static JSONObject fetchJson(Uri endpoint, int readTimeoutMs) {
        HttpURLConnection http = null;
        try {
            String cookie = CookieManager.getInstance().getCookie(endpoint.toString());
            if (cookie == null || cookie.trim().isEmpty()) return null;
            http = (HttpURLConnection) new URL(endpoint.toString()).openConnection();
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(3_000);
            http.setReadTimeout(readTimeoutMs);
            http.setUseCaches(false);
            http.setRequestProperty("Cookie", cookie);
            http.setRequestProperty("Accept", "application/json");
            if (http.getResponseCode() != HttpURLConnection.HTTP_OK) return null;
            try (InputStream input = http.getInputStream()) {
                ByteArrayOutputStream output = new ByteArrayOutputStream();
                byte[] buffer = new byte[4096];
                for (int count; (count = input.read(buffer)) != -1;) {
                    if (count > MAX_BYTES - output.size() || Thread.currentThread().isInterrupted()) {
                        return null;
                    }
                    output.write(buffer, 0, count);
                }
                return new JSONObject(new String(output.toByteArray(), StandardCharsets.UTF_8));
            }
        } catch (IOException | JSONException ignored) {
            return null;
        } finally {
            if (http != null) http.disconnect();
        }
    }

    static TorrentPlaybackStats parse(JSONObject data) {
        JSONObject torrent = data.optJSONObject("Torrent");
        if (torrent == null) torrent = data;
        boolean recognized = torrent.has("active_peers") || torrent.has("total_peers")
                || torrent.has("download_speed") || torrent.has("stat") && torrent.has("hash");
        if (!recognized) return null;
        // TorrServer omits zero-valued counters and rates from its statistics response.
        int active = torrent.optInt("active_peers", 0);
        int total = torrent.optInt("total_peers", 0);
        double rate = torrent.optDouble("download_speed", 0);
        if (active < 0 || total < 0 || !Double.isFinite(rate) || rate < 0) return null;
        return new TorrentPlaybackStats(active, Math.max(active, total), rate);
    }
}
