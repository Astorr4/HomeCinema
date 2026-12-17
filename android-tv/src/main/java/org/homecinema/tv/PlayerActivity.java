package org.homecinema.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.media3.common.AudioAttributes;
import androidx.media3.common.C;
import androidx.media3.common.Format;
import androidx.media3.common.MediaItem;
import androidx.media3.common.MediaMetadata;
import androidx.media3.common.PlaybackException;
import androidx.media3.common.Player;
import androidx.media3.common.TrackSelectionOverride;
import androidx.media3.common.TrackSelectionParameters;
import androidx.media3.common.Tracks;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.datasource.DefaultHttpDataSource;
import androidx.media3.exoplayer.DefaultRenderersFactory;
import androidx.media3.exoplayer.ExoPlayer;
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory;
import androidx.media3.ui.PlayerView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import org.homecinema.ServerOrigin;
import org.homecinema.ui.HomeCinemaUi;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

@UnstableApi
public final class PlayerActivity extends Activity {
    static final String MEDIA = "media";
    static final String PROGRESS = "progress";
    private static final String OFFLINE_URI = "offlineUri";
    private static final Locale RU = Locale.forLanguageTag("ru");
    private static final int STATS_INTERVAL_MS = 2500;
    private final ArrayList<MediaItem> media = new ArrayList<>();
    private final JSONArray progress = new JSONArray();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService statsWorker = Executors.newSingleThreadExecutor();
    private final ExecutorService chapterWorker = Executors.newSingleThreadExecutor();
    private final Runnable refreshStats = this::refreshStats;
    private final Runnable refreshSkip = this::refreshSkip;
    private final Set<TorrentChapters> skippedChapters = new HashSet<>();
    private List<TorrentChapters> chapters = Collections.emptyList();
    private TorrentChapters activeChapter;
    private Future<?> chapterRequest;
    private Uri chapterEndpoint;
    private int chapterGeneration;
    private ExoPlayer player;
    private String serverOrigin;
    private PlayerView playerView;
    private LinearLayout playerHeader;
    private TextView titleView;
    private TextView episodeView;
    private TextView connectionView;
    private ImageButton moreButton;
    private ImageButton subtitleButton;
    private Button skipButton;
    private boolean television;
    private Uri statsEndpoint;
    private TorrentPlaybackStats stats;
    private boolean readingStats;
    private boolean statsUnavailable;
    private int itemIndex;
    private int lastItemIndex = -1;
    private long position;
    private boolean playWhenReady = true;
    private boolean isOffline;
    private int initialAudioIndex = -1;
    private String initialAudioTitle = "";
    private boolean initialAudioPending;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        serverOrigin = ServerOrigin.get(this);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        try {
            readMedia();
        } catch (JSONException | IllegalArgumentException ignored) {
            toast("Ссылка на видео недоступна.");
            finish();
            return;
        }
        if (state != null) {
            itemIndex = Math.min(state.getInt("itemIndex"), media.size() - 1);
            position = state.getLong("position");
            playWhenReady = state.getBoolean("play");
        }
        FrameLayout root = new FrameLayout(this);
        television = CinemaActivity.isTelevision(this);
        root.setBackgroundColor(0xff000000);
        playerView = new PlayerView(this);
        playerView.setShowBuffering(PlayerView.SHOW_BUFFERING_WHEN_PLAYING);
        playerView.setControllerAutoShow(true);
        root.addView(playerView, new FrameLayout.LayoutParams(-1, -1));

        addHeader(root);
        addTrackControls();
        addSkipButton(root);
        playerView.setControllerVisibilityListener((PlayerView.ControllerVisibilityListener) visibility -> {
            if (visibility != View.VISIBLE && moreButton.hasFocus()) playerView.requestFocus();
            playerHeader.setVisibility(visibility);
            if (visibility == View.VISIBLE) scheduleStats(0);
            else clearStats();
        });
        setContentView(root);
        HomeCinemaUi.fitWindow(this, root, false);
        enterFullscreen();
        playerView.requestFocus();
    }

    private void addHeader(FrameLayout root) {
        playerHeader = new LinearLayout(this);
        playerHeader.setGravity(Gravity.TOP);
        playerHeader.setPadding(dp(20), dp(14), dp(14), dp(22));
        playerHeader.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                new int[] {0xe60b1020, 0x990b1020, 0x000b1020}));
        LinearLayout details = new LinearLayout(this);
        details.setOrientation(LinearLayout.VERTICAL);
        titleView = headerText(details, 22, Color.WHITE);
        titleView.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        episodeView = headerText(details, 14, 0xffe1e9fa);
        connectionView = headerText(details, 14, 0xffa4efda);
        connectionView.setPadding(0, dp(4), 0, 0);
        playerHeader.addView(details, new LinearLayout.LayoutParams(0, -2, 1));
        moreButton = controlButton("Другие действия",
                androidx.media3.ui.R.drawable.exo_styled_controls_overflow_show);
        moreButton.setOnClickListener(v -> showTracksMenu());
        playerHeader.addView(moreButton, new LinearLayout.LayoutParams(dp(48), dp(48)));
        root.addView(playerHeader, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));
        playerHeader.setVisibility(playerView.isControllerFullyVisible() ? View.VISIBLE : View.GONE);
        showMedia(media.get(itemIndex));
    }

    private TextView headerText(LinearLayout parent, int size, int color) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        view.setTextColor(color);
        view.setMaxLines(1);
        view.setEllipsize(TextUtils.TruncateAt.END);
        parent.addView(view, new LinearLayout.LayoutParams(-1, -2));
        return view;
    }

    private void addTrackControls() {
        LinearLayout controls = playerView.findViewById(androidx.media3.ui.R.id.exo_basic_controls);
        View settings = controls.findViewById(androidx.media3.ui.R.id.exo_settings);
        int index = controls.indexOfChild(settings);
        ImageButton audio = controlButton("Аудиодорожки",
                androidx.media3.ui.R.drawable.exo_styled_controls_audiotrack);
        audio.setOnClickListener(v -> showTracks("Аудиодорожка", C.TRACK_TYPE_AUDIO));
        controls.addView(audio, index, new LinearLayout.LayoutParams(dp(48), dp(48)));
        subtitleButton = controlButton("Субтитры",
                androidx.media3.ui.R.drawable.exo_styled_controls_subtitle_off);
        subtitleButton.setOnClickListener(v -> showTracks("Субтитры", C.TRACK_TYPE_TEXT));
        controls.addView(subtitleButton, index + 1, new LinearLayout.LayoutParams(dp(48), dp(48)));
    }

    private ImageButton controlButton(String label, int icon) {
        ImageButton button = new ImageButton(this);
        button.setContentDescription(label);
        button.setImageResource(icon);
        button.setImageTintList(ColorStateList.valueOf(Color.WHITE));
        button.setFocusable(true);
        button.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        button.setPadding(dp(10), dp(10), dp(10), dp(10));
        button.setBackground(focusBackground(Color.TRANSPARENT));
        return button;
    }

    private StateListDrawable focusBackground(int idleColor) {
        StateListDrawable background = new StateListDrawable();
        GradientDrawable highlight = new GradientDrawable();
        highlight.setColor(0x664caa98);
        highlight.setCornerRadius(dp(10));
        highlight.setStroke(dp(2), 0xffa4efda);
        background.addState(new int[] {android.R.attr.state_focused}, highlight);
        background.addState(new int[] {android.R.attr.state_pressed},
                new ColorDrawable(0x664caa98));
        GradientDrawable idle = new GradientDrawable();
        idle.setColor(idleColor);
        idle.setCornerRadius(dp(10));
        background.addState(new int[0], idle);
        return background;
    }

    private void addSkipButton(FrameLayout root) {
        skipButton = new Button(this);
        skipButton.setText("Пропустить");
        skipButton.setAllCaps(false);
        skipButton.setTextColor(Color.WHITE);
        skipButton.setFocusable(true);
        skipButton.setPadding(dp(18), 0, dp(18), 0);
        skipButton.setBackground(focusBackground(0xe6222c40));
        skipButton.setVisibility(View.GONE);
        skipButton.setOnClickListener(v -> {
            if (player == null || activeChapter == null) return;
            TorrentChapters chapter = activeChapter;
            skippedChapters.add(chapter);
            showSkip(null);
            player.seekTo(Math.min(chapter.endMs(), player.getDuration()));
        });
        FrameLayout.LayoutParams placement = new FrameLayout.LayoutParams(
                -2, dp(48), Gravity.BOTTOM | Gravity.END);
        placement.setMargins(dp(24), 0, dp(24), dp(108));
        root.addView(skipButton, placement);
    }

    private void readMedia() throws JSONException {
        String offline = getIntent().getStringExtra(OFFLINE_URI);
        if (offline != null) {
            Uri uri = Uri.parse(offline);
            if (!"content".equals(uri.getScheme()) && !"file".equals(uri.getScheme())) {
                throw new IllegalArgumentException("Invalid offline URI");
            }
            isOffline = true;
            media.add(mediaItem(uri, getIntent().getStringExtra("offlineTitle"), "", "", null));
            return;
        }
        JSONObject data = new JSONObject(getIntent().getStringExtra(MEDIA));
        Uri primary = onlineUri(data.optString("url"));
        if (primary == null) throw new IllegalArgumentException("Invalid playback URI");
        JSONArray playlist = data.optJSONArray("playlist");
        boolean found = false;
        if (playlist != null) {
            for (int i = 0; i < playlist.length() && i < 120; i++) {
                JSONObject entry = playlist.optJSONObject(i);
                if (entry == null) continue;
                Uri url = onlineUri(entry.optString("url"));
                if (url == null) continue;
                if (!found && url.equals(primary)) {
                    itemIndex = media.size();
                    found = true;
                }
                media.add(mediaItem(url, entry));
            }
        }
        if (!found) {
            media.clear();
            media.add(mediaItem(primary, data));
        }
        position = Math.max(0, data.optLong("position")) * 1000;
        initialAudioIndex = data.optInt("audioIndex", -1);
        initialAudioTitle = data.optString("audioTitle").trim();
        initialAudioPending = initialAudioIndex >= 0;
    }

    private static Uri onlineUri(String value) {
        Uri uri = Uri.parse(value);
        return "https".equalsIgnoreCase(uri.getScheme()) && uri.getHost() != null
                && uri.getUserInfo() == null ? uri : null;
    }

    private static MediaItem mediaItem(Uri url, JSONObject data) {
        String title = data.optString("movieTitle").trim();
        if (title.isEmpty()) title = data.optString("title");
        return mediaItem(url, title, data.optString("subtitle"), data.optString("key"),
                TorrentChapters.Episode.parse(data.optJSONObject("episode")));
    }

    private static MediaItem mediaItem(Uri url, String title, String subtitle, String key,
            TorrentChapters.Episode episode) {
        return new MediaItem.Builder().setUri(url).setMediaId(key).setTag(episode)
                .setMediaMetadata(new MediaMetadata.Builder().setTitle(title).setSubtitle(subtitle).build()).build();
    }

    @Override protected void onStart() {
        super.onStart();
        if (playerView == null || player != null) return;
        DefaultHttpDataSource.Factory http = new DefaultHttpDataSource.Factory()
                .setUserAgent("HomeCinema/1.0").setConnectTimeoutMs(15_000).setReadTimeoutMs(35_000);
        DefaultRenderersFactory renderers = new DefaultRenderersFactory(this)
                .setExtensionRendererMode(DefaultRenderersFactory.EXTENSION_RENDERER_MODE_ON)
                .setEnableDecoderFallback(true);
        player = new ExoPlayer.Builder(this, renderers)
                .setMediaSourceFactory(new DefaultMediaSourceFactory(this).setDataSourceFactory(
                        new androidx.media3.datasource.DefaultDataSource.Factory(this, http)))
                .setAudioAttributes(AudioAttributes.DEFAULT, true)
                .build();
        player.addListener(new Player.Listener() {
            @Override public void onPlayerError(PlaybackException error) {
                renderConnection();
                new AlertDialog.Builder(PlayerActivity.this)
                        .setTitle("Не удалось воспроизвести видео")
                        .setMessage(error.getErrorCodeName())
                        .setPositiveButton("Повторить", (dialog, button) -> {
                            if (player != null) player.prepare();
                        })
                        .setNeutralButton("Внешний плеер", (dialog, button) -> openExternal())
                        .setNegativeButton("Назад", (dialog, button) -> finish())
                        .show();
            }

            @Override public void onMediaItemTransition(MediaItem item, int reason) {
                showMedia(item);
                clearChapters();
                if (item != null && item.localConfiguration != null && !isOffline) {
                    chapterEndpoint = TorrentChapters.endpoint(serverOrigin, item.localConfiguration.uri,
                            item.localConfiguration.tag);
                }
                loadChapters();
            }

            @Override public void onPlaybackStateChanged(int state) {
                renderConnection();
                loadChapters();
                refreshSkip();
            }

            @Override public void onIsPlayingChanged(boolean isPlaying) {
                refreshSkip();
            }

            @Override public void onPlayWhenReadyChanged(boolean play, int reason) {
                renderConnection();
            }

            @Override public void onTracksChanged(Tracks tracks) {
                selectInitialAudio(tracks);
                boolean selected = tracks.isTypeSelected(C.TRACK_TYPE_TEXT);
                subtitleButton.setImageResource(selected
                        ? androidx.media3.ui.R.drawable.exo_styled_controls_subtitle_on
                        : androidx.media3.ui.R.drawable.exo_styled_controls_subtitle_off);
                subtitleButton.setContentDescription(selected ? "Субтитры включены" : "Субтитры");
            }

            @Override public void onPositionDiscontinuity(Player.PositionInfo oldPosition,
                    Player.PositionInfo newPosition, int reason) {
                if (reason == Player.DISCONTINUITY_REASON_AUTO_TRANSITION
                        || oldPosition.mediaItemIndex != newPosition.mediaItemIndex) {
                    rememberItem(oldPosition.mediaItem, oldPosition.positionMs, C.TIME_UNSET);
                }
                refreshSkip();
            }
        });
        playerView.setPlayer(player);
        player.setMediaItems(media, itemIndex, position);
        player.setPlayWhenReady(playWhenReady);
        player.prepare();
        scheduleStats(0);
    }

    private void selectInitialAudio(Tracks tracks) {
        if (!initialAudioPending) return;
        int ordinal = 0;
        TrackSelectionOverride fallback = null;
        TrackSelectionOverride match = null;
        for (Tracks.Group group : tracks.getGroups()) {
            if (group.getType() != C.TRACK_TYPE_AUDIO) continue;
            for (int i = 0; i < group.length; i++, ordinal++) {
                if (!group.isTrackSupported(i)) continue;
                if (ordinal == initialAudioIndex) fallback = new TrackSelectionOverride(group.getMediaTrackGroup(), i);
                String label = group.getTrackFormat(i).label;
                if (!initialAudioTitle.isEmpty() && initialAudioTitle.equalsIgnoreCase(label)) {
                    match = new TrackSelectionOverride(group.getMediaTrackGroup(), i);
                    break;
                }
            }
            if (match != null) break;
        }
        if (ordinal == 0 && match == null) return;
        initialAudioPending = false;
        TrackSelectionOverride selected = match != null ? match : fallback;
        if (selected != null) player.setTrackSelectionParameters(player.getTrackSelectionParameters()
                .buildUpon().setOverrideForType(selected).build());
    }

    @Override protected void onStop() {
        clearChapters();
        if (player != null) {
            snapshot();
            playerView.setPlayer(null);
            player.release();
            player = null;
        }
        clearStats();
        super.onStop();
    }

    @Override protected void onDestroy() {
        statsWorker.shutdownNow();
        chapterWorker.shutdownNow();
        super.onDestroy();
    }

    private void loadChapters() {
        if (chapterEndpoint == null || player.getPlaybackState() != Player.STATE_READY) return;
        Uri endpoint = chapterEndpoint;
        chapterEndpoint = null;
        int generation = chapterGeneration;
        chapterRequest = chapterWorker.submit(() -> {
            List<TorrentChapters> result = TorrentChapters.fetch(endpoint);
            if (Thread.currentThread().isInterrupted()) return;
            main.post(() -> {
                if (chapterGeneration != generation || player == null) return;
                chapters = result;
                refreshSkip();
            });
        });
    }

    private void clearChapters() {
        chapterGeneration++;
        if (chapterRequest != null) chapterRequest.cancel(true);
        chapterRequest = null;
        chapterEndpoint = null;
        chapters = Collections.emptyList();
        skippedChapters.clear();
        main.removeCallbacks(refreshSkip);
        showSkip(null);
    }

    private void refreshSkip() {
        main.removeCallbacks(refreshSkip);
        TorrentChapters current = null;
        if (player != null && !chapters.isEmpty() && player.getDuration() > 0) {
            long now = player.getCurrentPosition();
            for (TorrentChapters chapter : chapters) {
                if (now >= chapter.startMs() && now < chapter.endMs() && !skippedChapters.contains(chapter)) {
                    current = chapter;
                    break;
                }
            }
            if (player.isPlaying()) main.postDelayed(refreshSkip, 250);
        }
        showSkip(current);
    }

    private void showSkip(TorrentChapters chapter) {
        if (skipButton == null || chapter == activeChapter) return;
        activeChapter = chapter;
        if (chapter == null) {
            boolean focused = skipButton.hasFocus();
            skipButton.setVisibility(View.GONE);
            if (focused) playerView.requestFocus();
        } else {
            skipButton.setText(chapter.estimated() ? "Пропустить · IntroDB" : "Пропустить");
            skipButton.setVisibility(View.VISIBLE);
            if (television) skipButton.requestFocus();
        }
    }

    private void showMedia(MediaItem item) {
        CharSequence title = item == null ? null : item.mediaMetadata.title;
        CharSequence subtitle = item == null ? null : item.mediaMetadata.subtitle;
        titleView.setText(TextUtils.isEmpty(title) ? "Видео" : title);
        episodeView.setText(subtitle);
        episodeView.setVisibility(TextUtils.isEmpty(subtitle) || TextUtils.equals(title, subtitle)
                ? View.GONE : View.VISIBLE);
        statsEndpoint = item == null || item.localConfiguration == null || isOffline
                ? null : TorrentPlaybackStats.endpoint(serverOrigin, item.localConfiguration.uri);
        clearStats();
        scheduleStats(0);
    }

    private void clearStats() {
        main.removeCallbacks(refreshStats);
        stats = null;
        statsUnavailable = false;
        if (connectionView != null) renderConnection();
    }

    private boolean canReadStats() {
        return player != null && !isFinishing() && statsEndpoint != null
                && playerHeader.getVisibility() == View.VISIBLE;
    }

    private void scheduleStats(long delay) {
        main.removeCallbacks(refreshStats);
        if (canReadStats() && !readingStats) main.postDelayed(refreshStats, delay);
    }

    private void refreshStats() {
        if (!canReadStats() || readingStats) return;
        Uri endpoint = statsEndpoint;
        ExoPlayer owner = player;
        readingStats = true;
        statsWorker.execute(() -> {
            TorrentPlaybackStats result = TorrentPlaybackStats.fetch(endpoint);
            main.post(() -> {
                readingStats = false;
                boolean current = owner == player && endpoint.equals(statsEndpoint);
                if (current && canReadStats()) {
                    stats = result;
                    statsUnavailable = result == null;
                    renderConnection();
                }
                scheduleStats(current ? STATS_INTERVAL_MS : 0);
            });
        });
    }

    private void renderConnection() {
        String playbackStatus = "";
        if (player != null) {
            if (player.getPlayerError() != null) playbackStatus = "Ошибка воспроизведения";
            else if (!player.getPlayWhenReady()) playbackStatus = "Пауза";
            else if (player.getPlaybackState() == Player.STATE_BUFFERING) playbackStatus = "Буферизация";
            else if (player.getPlaybackState() == Player.STATE_ENDED) playbackStatus = "Просмотр завершён";
        }
        String connection;
        if (isOffline) connection = "Офлайн";
        else if (statsEndpoint == null) connection = "Онлайн";
        else if (stats == null) connection = statsUnavailable
                ? "Статистика раздачи недоступна" : "Подключение к раздаче…";
        else connection = String.format(RU, "Пиры %d/%d · ↓ %.2f Мбит/с",
                    stats.activePeers(), stats.totalPeers(), stats.bytesPerSecond() * 8 / 1_000_000);
        connectionView.setText(playbackStatus.isEmpty() ? connection : connection + " · " + playbackStatus);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        snapshot();
        state.putInt("itemIndex", itemIndex);
        state.putLong("position", position);
        state.putBoolean("play", playWhenReady);
        super.onSaveInstanceState(state);
    }

    private void snapshot() {
        if (player == null) return;
        itemIndex = player.getCurrentMediaItemIndex();
        position = player.getCurrentPosition();
        playWhenReady = player.getPlayWhenReady();
        rememberItem(player.getCurrentMediaItem(), position, player.getDuration());
    }

    private void rememberItem(MediaItem item, long time, long duration) {
        if (item == null || item.mediaId.isEmpty() || time < 0 || isOffline) return;
        try {
            JSONObject row = new JSONObject().put("key", item.mediaId).put("time", time / 1000);
            if (duration > 0) row.put("duration", duration / 1000);
            if (lastItemIndex >= 0 && item.mediaId.equals(progress.getJSONObject(lastItemIndex).optString("key"))) {
                progress.put(lastItemIndex, row);
            } else {
                if (progress.length() >= 120) progress.remove(0);
                progress.put(row);
                lastItemIndex = progress.length() - 1;
            }
            setResult(RESULT_OK, new Intent().putExtra(PROGRESS, progress.toString()));
        } catch (JSONException ignored) {}
    }

    @Override public void finish() {
        snapshot();
        super.finish();
    }

    private void showTracksMenu() {
        if (player == null) return;
        new AlertDialog.Builder(this).setTitle("Другие действия")
                .setItems(new String[] { "Видеодорожка" }, (dialog, selected) ->
                        showTracks("Видеодорожка", C.TRACK_TYPE_VIDEO))
                .setNeutralButton("Внешний плеер", (dialog, button) -> openExternal())
                .setNegativeButton("Назад", null).show();
    }

    private void showTracks(String title, int type) {
        if (player == null) return;
        MediaItem current = player.getCurrentMediaItem();
        ArrayList<String> labels = new ArrayList<>();
        ArrayList<TrackSelectionOverride> overrides = new ArrayList<>();
        labels.add("Авто");
        overrides.add(null);
        boolean text = type == C.TRACK_TYPE_TEXT;
        if (text) {
            labels.add("Выключить");
            overrides.add(null);
        }
        int checked = text && player.getTrackSelectionParameters().disabledTrackTypes.contains(type) ? 1 : 0;
        for (Tracks.Group group : player.getCurrentTracks().getGroups()) {
            if (group.getType() != type) continue;
            for (int index = 0; index < group.length; index++) {
                if (!group.isTrackSupported(index)) continue;
                labels.add(trackLabel(group.getTrackFormat(index), type, labels.size() - (text ? 1 : 0)));
                overrides.add(new TrackSelectionOverride(group.getMediaTrackGroup(), index));
                if (group.isTrackSelected(index)) checked = labels.size() - 1;
            }
        }
        if (labels.size() == (text ? 2 : 1)) {
            new AlertDialog.Builder(this).setTitle(title).setMessage("Доступных дорожек пока нет.")
                    .setPositiveButton("Закрыть", null).show();
            return;
        }
        AlertDialog trackDialog = new AlertDialog.Builder(this).setTitle(title)
                .setSingleChoiceItems(labels.toArray(new String[0]), checked, (dialog, index) -> {
                    if (player != null && current == player.getCurrentMediaItem()) {
                        TrackSelectionParameters.Builder parameters = player.getTrackSelectionParameters().buildUpon()
                                .clearOverridesOfType(type).setTrackTypeDisabled(type, text && index == 1);
                        TrackSelectionOverride override = overrides.get(index);
                        if (override != null) parameters.setOverrideForType(override);
                        player.setTrackSelectionParameters(parameters.build());
                    }
                    dialog.dismiss();
                }).setNegativeButton("Назад", null).show();
        trackDialog.setOnDismissListener(dismissed -> {
            if (player != null) playerView.showController();
        });
    }

    private static String trackLabel(Format format, int type, int number) {
        ArrayList<String> facts = new ArrayList<>();
        if (format.label != null && !format.label.trim().isEmpty()) facts.add(format.label);
        if (format.language != null && !"und".equals(format.language)) {
            facts.add(Locale.forLanguageTag(format.language).getDisplayLanguage(RU));
        }
        if (format.height > 0 && type == C.TRACK_TYPE_VIDEO) facts.add(format.height + "p");
        if (format.channelCount > 0 && type == C.TRACK_TYPE_AUDIO) {
            String channels = format.channelCount == 8 ? "7.1" : format.channelCount == 6 ? "5.1" :
                    format.channelCount + " кан.";
            facts.add(channels);
        }
        if (format.sampleMimeType != null && type != C.TRACK_TYPE_TEXT) {
            String mime = format.sampleMimeType;
            switch (mime) {
                case "audio/ac3": facts.add("Dolby Digital"); break;
                case "audio/eac3": facts.add("Dolby Digital Plus"); break;
                case "audio/eac3-joc": facts.add("Dolby Digital Plus Atmos"); break;
                case "audio/true-hd": facts.add("Dolby TrueHD"); break;
                case "video/hevc": facts.add("HEVC"); break;
                case "video/avc": facts.add("H.264"); break;
                default: facts.add(mime.substring(mime.indexOf('/') + 1));
            }
        }
        return facts.isEmpty() ? "Дорожка " + number : number + " · " + String.join(" · ", facts);
    }

    private void openExternal() {
        if (player == null) return;
        MediaItem current = player.getCurrentMediaItem();
        if (current == null || current.localConfiguration == null) return;
        Uri uri = current.localConfiguration.uri;
        if ("file".equals(uri.getScheme())) {
            toast("Этот файл сохранён во внутреннем хранилище HomeCinema.");
            return;
        }
        try {
            Intent external = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, "video/*")
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            external.putExtra("position", player.getCurrentPosition());
            startActivity(Intent.createChooser(external, "Открыть видео"));
            player.pause();
        } catch (ActivityNotFoundException ignored) {
            toast("Подходящий внешний плеер не найден.");
        }
    }

    @Override public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MEDIA_AUDIO_TRACK) {
            showTracks("Аудиодорожка", C.TRACK_TYPE_AUDIO);
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_TV_CONTENTS_MENU) {
            showTracksMenu();
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    private void enterFullscreen() {
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = getWindow().getInsetsController();
            if (controller != null) {
                controller.hide(WindowInsets.Type.systemBars());
                controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                    | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        }
    }

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }
}
