package org.homecinema.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import android.content.Intent;
import android.net.Uri;
import android.view.View;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.GraphicsMode;

import java.util.function.Predicate;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class NativePlayerTest {
    private static final String ORIGIN = "https://cinema.example.test";
    private static final String HASH = "0123456789abcdef0123456789abcdef01234567";
    private static final String QUERY = "?link=" + HASH + "&index=21";

    @Test
    public void statsNeverForwardStreamTicketsOrUseOtherOrigins() {
        String path = "/torrserver/stream/test.mp4" + QUERY + "&play=1";
        assertEquals(ORIGIN + "/torrserver/stream" + QUERY + "&stat=1",
                TorrentPlaybackStats.endpoint(ORIGIN, Uri.parse(ORIGIN + path + "&hc_access=ticket")).toString());
        assertNull(TorrentPlaybackStats.endpoint(ORIGIN, Uri.parse("https://elsewhere.test" + path)));
        assertNull(TorrentPlaybackStats.endpoint(ORIGIN, Uri.parse("https://cinema.example.test:8443" + path)));
        assertNull(TorrentPlaybackStats.endpoint(ORIGIN, Uri.parse(ORIGIN + path + "&index=22")));
        assertNull(TorrentPlaybackStats.endpoint(ORIGIN, Uri.parse(ORIGIN + "/video.mp4" + QUERY)));
    }

    @Test
    public void torrentStatsDistinguishIdleRatesFromInvalidResponses() throws Exception {
        assertEquals(new TorrentPlaybackStats(1, 8, 0), TorrentPlaybackStats.parse(
                new JSONObject("{\"active_peers\":1,\"total_peers\":8}")));
        assertEquals(new TorrentPlaybackStats(2, 8, 125000), TorrentPlaybackStats.parse(
                new JSONObject("{\"Torrent\":{\"active_peers\":2,\"total_peers\":8,\"download_speed\":125000}}")));
        assertNull(TorrentPlaybackStats.parse(new JSONObject("{\"error\":\"not found\"}")));
    }

    @Test
    public void chaptersUseTheCurrentTorrentFileAndDecodeSeconds() throws Exception {
        String path = "/torrserver/stream/episode.mkv" + QUERY + "&play=1&hc_access=ticket";
        Uri playback = Uri.parse(ORIGIN + path);
        assertEquals(ORIGIN + "/homecinema-chapters?hash=" + HASH + "&index=21",
                TorrentChapters.endpoint(ORIGIN, playback, null).toString());
        var episode = TorrentChapters.Episode.parse(new JSONObject(
                "{\"imdb\":\"tt31510819\",\"season\":2,\"number\":7}"));
        assertEquals(ORIGIN + "/homecinema-chapters?hash=" + HASH
                        + "&index=21&imdb_id=tt31510819&season=2&episode=7",
                TorrentChapters.endpoint(ORIGIN, playback, episode).toString());
        assertNull(TorrentChapters.endpoint(ORIGIN, Uri.parse("https://elsewhere.test" + path), episode));
        var chapters = TorrentChapters.parse(new JSONObject(
                "{\"segments\":[{\"start\":7,\"end\":66.25},{\"start\":99,\"end\":10},"
                        + "{\"start\":240,\"end\":289,\"estimated\":true}]}"));
        assertEquals(2, chapters.size());
        assertEquals(new TorrentChapters(7000, 66250, false), chapters.get(0));
        assertEquals(new TorrentChapters(240000, 289000, true), chapters.get(1));
    }

    @Test
    @GraphicsMode(GraphicsMode.Mode.NATIVE)
    public void titleAndDirectTrackControlsAreInflated() throws Exception {
        JSONObject media = new JSONObject().put("url", "https://example.test/episode.mkv")
                .put("title", "episode.mkv").put("movieTitle", "Название сериала")
                .put("subtitle", "Серия 3");
        Intent intent = new Intent().putExtra(PlayerActivity.MEDIA, media.toString());
        try (var controller = Robolectric.buildActivity(PlayerActivity.class, intent).create()) {
            PlayerActivity activity = controller.get();
            View root = activity.findViewById(android.R.id.content);
            assertNotNull(find(root, view -> view instanceof TextView text
                    && "Название сериала".contentEquals(text.getText())));
            assertNotNull(find(root, view -> view instanceof TextView text
                    && "Серия 3".contentEquals(text.getText())));
            LinearLayout controls = activity.findViewById(androidx.media3.ui.R.id.exo_basic_controls);
            for (String label : new String[] { "Аудиодорожки", "Субтитры" }) {
                View button = find(controls, view -> label.equals(view.getContentDescription()));
                assertNotNull(button);
                assertTrue(button.isFocusable() && button.isClickable());
            }
        }
    }

    private static View find(View view, Predicate<View> matches) {
        if (matches.test(view)) return view;
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                View result = find(group.getChildAt(i), matches);
                if (result != null) return result;
            }
        }
        return null;
    }
}
