package org.homecinema.tv;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.UiModeManager;
import android.content.ActivityNotFoundException;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.Display;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.HttpAuthHandler;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.Toast;

import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import androidx.core.content.pm.PackageInfoCompat;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import org.homecinema.ServerOrigin;
import org.homecinema.ui.HomeCinemaUi;

import java.util.Collections;

import static org.homecinema.ui.HomeCinemaUi.Action.PRIMARY;
import static org.homecinema.ui.HomeCinemaUi.Action.SECONDARY;

public final class CinemaActivity extends Activity {
    private static final int PLAYBACK = 1;
    private static final long CONNECTION_TIMEOUT_MS = 25_000;
    private String origin;
    private WebView web;
    private FrameLayout root;
    private ScrollView offline;
    private AppUpdates updates;
    private VoiceSearch voiceSearch;
    private AppSignIn signIn;
    private boolean retriedConnection;
    private ProgressBar connecting;
    private final Runnable connectionTimeout = () -> {
        if (!isFinishing() && !isDestroyed()) showOffline("Время ожидания подключения истекло.");
    };

    @SuppressLint("SetJavaScriptEnabled")
    @Override public void onCreate(Bundle state) {
        setTheme(R.style.HomeCinemaTheme);
        super.onCreate(state);
        web = new WebView(this);
        root = new FrameLayout(this);
        root.setBackgroundColor(HomeCinemaUi.BACKGROUND);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        HomeCinemaUi.fitWindow(this, root, true);
        web.setBackgroundColor(HomeCinemaUi.BACKGROUND);
        origin = ServerOrigin.get(this);
        if (origin == null) {
            showOffline();
            offerConnection(getIntent());
            return;
        }
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            web.loadData("<h2>HomeCinema</h2><p>Обновите Android System WebView или Chrome, чтобы открыть приложение.</p>",
                    "text/html; charset=utf-8", null);
            return;
        }

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setUserAgentString(settings.getUserAgentString() + " lampa_client homecinema_native"
                + " homecinema_app/" + installedVersion() + AppSignIn.AGENT);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        signIn = new AppSignIn(this, origin);
        updates = new AppUpdates(this, origin);
        voiceSearch = new VoiceSearch(this);
        WebViewCompat.addWebMessageListener(web, "HomeCinemaVoice", Collections.singleton(origin),
                (view, message, origin, mainFrame, reply) -> {
                    if (mainFrame && isHomeCinema(origin)) voiceSearch.start(message.getData(), reply);
                });

        WebViewCompat.addWebMessageListener(web, "HomeCinemaNative", Collections.singleton(origin),
                (view, message, origin, mainFrame, reply) -> {
                    if (!mainFrame || !isHomeCinema(origin)) return;
                    String raw = message.getData();
                    if (raw == null || raw.length() > 350_000) return;
                    try {
                        JSONObject call = new JSONObject(raw);
                        switch (call.optString("action")) {
                            case "play":
                                String payload = call.getJSONObject("media").toString();
                                startActivityForResult(new Intent(this, PlayerActivity.class)
                                        .putExtra(PlayerActivity.MEDIA, payload), PLAYBACK);
                                break;
                            case "open":
                                openLink(Uri.parse(call.optString("url")));
                                break;
                            case "downloads":
                                openDownloads(null);
                                break;
                            case "display":
                                JSONObject answer = new JSONObject().put("action", "display")
                                        .put("id", call.getInt("id")).put("display", displayInfo());
                                reply.postMessage(answer.toString());
                                break;
                            case "exit":
                                finish();
                                break;
                            case "signInUpdated":
                                signIn.signInUpdated();
                                updates.check();
                                break;
                        }
                    } catch (JSONException ignored) {
                        toast("HomeCinema не удалось обработать запрос.");
                    }
                });
        web.setWebViewClient(new WebViewClient() {
            @Override public void onReceivedHttpAuthRequest(WebView view, HttpAuthHandler handler,
                    String host, String realm) {
                handler.cancel();
                if (connecting != null) showOffline("Сервер запросил дополнительную HTTP-авторизацию.");
            }

            @Override public void onPageCommitVisible(WebView view, String url) {
                if (isHomeCinema(Uri.parse(url))) stopWatchingConnection();
            }

            @Override public void onPageFinished(WebView view, String url) {
                if (offline == null && isHomeCinema(Uri.parse(url))) {
                    signIn.onPageFinished(view);
                    updates.check();
                }
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (!request.isForMainFrame()) return false;
                Uri url = request.getUrl();
                if (isHomeCinema(url)) return false;
                if (request.hasGesture() || isDownload(url)) {
                    openLink(url);
                } else if (connecting != null) {
                    showOffline("Сервер перенаправил на другой адрес.");
                }
                return true;
            }

            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (!request.isForMainFrame() || offline != null) return;
                int code = error.getErrorCode();
                boolean disconnected = code == ERROR_CONNECT || code == ERROR_IO || code == ERROR_TIMEOUT
                        || error.getDescription().toString().contains("ERR_CONNECTION_CLOSED");
                if (disconnected && !retriedConnection && isHomeCinema(request.getUrl())) {
                    retriedConnection = true;
                    view.post(() -> {
                        if (!isFinishing() && !isDestroyed() && offline == null) {
                            watchConnection();
                            view.loadUrl(origin + "/");
                        }
                    });
                    return;
                }
                showOffline(error.getDescription());
            }

            @Override public void onReceivedHttpError(WebView view, WebResourceRequest request,
                    WebResourceResponse error) {
                int status = error.getStatusCode();
                if (request.isForMainFrame() && status >= 400 && status != 401) {
                    showOffline("Ошибка HTTP " + status);
                }
            }
        });
        watchConnection();
        signIn.restore(() -> {
            if (offline != null) return;
            if (state == null || !origin.equals(state.getString("serverOrigin"))
                    || web.restoreState(state) == null) web.loadUrl(origin + "/");
        });
        web.requestFocus();
        offerConnection(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        offerConnection(intent);
    }

    private void offerConnection(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction())) return;
        String address = ServerOrigin.fromConnectionLink(intent.getData());
        setIntent(new Intent(this, CinemaActivity.class));
        if (address != null && !address.equals(origin)) configureServer(address);
    }

    private boolean isHomeCinema(Uri url) {
        return ServerOrigin.matches(origin, url);
    }

    private long installedVersion() {
        try {
            return PackageInfoCompat.getLongVersionCode(getPackageManager().getPackageInfo(getPackageName(), 0));
        } catch (PackageManager.NameNotFoundException ignored) {
            return 0;
        }
    }

    private static boolean isDownload(Uri url) {
        return "homecinema-download".equals(url.getScheme()) && "file".equals(url.getEncodedAuthority());
    }

    private void openDownloads(Uri url) {
        Intent intent = new Intent(this, org.homecinema.download.MainActivity.class);
        if (url != null) intent.setAction(Intent.ACTION_VIEW).setData(url);
        startActivity(intent);
    }

    private void showOffline() {
        showOffline(null);
    }

    private void watchConnection() {
        stopWatchingConnection();
        connecting = new ProgressBar(this);
        connecting.setContentDescription("Подключение к HomeCinema");
        root.addView(connecting, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
        web.postDelayed(connectionTimeout, CONNECTION_TIMEOUT_MS);
    }

    private void stopWatchingConnection() {
        web.removeCallbacks(connectionTimeout);
        if (connecting != null) {
            root.removeView(connecting);
            connecting = null;
        }
    }

    private void showOffline(CharSequence detail) {
        if (offline != null) return;
        stopWatchingConnection();
        web.stopLoading();
        LinearLayout layout = HomeCinemaUi.column(this);
        HomeCinemaUi.row(layout, HomeCinemaUi.text(this,
                origin == null ? "Подключение к HomeCinema" : "Сервер недоступен", 28, HomeCinemaUi.TEXT, true), 0);
        if (origin != null) {
            HomeCinemaUi.row(layout, HomeCinemaUi.text(this, origin, 16, HomeCinemaUi.MUTED, false), 8);
        }
        if (detail != null) {
            HomeCinemaUi.row(layout, HomeCinemaUi.text(this, detail.toString(), 16, HomeCinemaUi.MUTED, false), 8);
        }
        HomeCinemaUi.row(layout, HomeCinemaUi.text(this,
                "Скачанные видео можно открыть без интернета.", 16, HomeCinemaUi.MUTED, false), 8);
        Button downloads = HomeCinemaUi.button(this, "Скачанные файлы", PRIMARY);
        downloads.setOnClickListener(v -> openDownloads(null));
        HomeCinemaUi.row(layout, downloads, 22);
        if (origin != null) {
            Button retry = HomeCinemaUi.button(this, "Повторить подключение", SECONDARY);
            retry.setOnClickListener(v -> {
                root.removeView(offline);
                offline = null;
                retriedConnection = false;
                web.setVisibility(View.VISIBLE);
                watchConnection();
                web.loadUrl(origin + "/");
                web.requestFocus();
            });
            HomeCinemaUi.row(layout, retry, 10);
        }
        Button configure = HomeCinemaUi.button(this, "Адрес сервера", SECONDARY);
        configure.setOnClickListener(v -> configureServer());
        HomeCinemaUi.row(layout, configure, 10);
        offline = HomeCinemaUi.page(this, layout, true);
        web.setVisibility(View.INVISIBLE);
        root.addView(offline, new FrameLayout.LayoutParams(-1, -1));
        configure.requestFocus();
    }

    private void configureServer() {
        configureServer(origin);
    }

    private void configureServer(String suggestedAddress) {
        EditText address = new EditText(this);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setSingleLine(true);
        address.setHint("https://cinema.example.test");
        address.setText(suggestedAddress);
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle("Адрес сервера HomeCinema")
                .setView(address).setNegativeButton("Отмена", null).setPositiveButton("Подключиться", null)
                .create();
        dialog.setOnShowListener(ignored -> {
            address.requestFocus();
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
                if (!ServerOrigin.save(this, address.getText().toString())) {
                    address.setError("Укажите HTTPS-адрес сервера без пути");
                    return;
                }
                dialog.dismiss();
                recreate();
            });
        });
        dialog.show();
    }

    private void openLink(Uri url) {
        if (isDownload(url)) {
            openDownloads(url);
            return;
        }
        String scheme = url.getScheme();
        if (!"https".equals(scheme) && !"http".equals(scheme) && !"magnet".equals(scheme)) return;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException ignored) {
            toast("На устройстве нет приложения для этой ссылки.");
        }
    }

    static boolean isTelevision(Context context) {
        UiModeManager ui = context.getSystemService(UiModeManager.class);
        return (ui != null && ui.getCurrentModeType() == Configuration.UI_MODE_TYPE_TELEVISION)
                || context.getPackageManager().hasSystemFeature(PackageManager.FEATURE_LEANBACK);
    }

    private JSONObject displayInfo() throws JSONException {
        Display display = Build.VERSION.SDK_INT >= 30 ? getDisplay() : getWindowManager().getDefaultDisplay();
        JSONObject data = new JSONObject().put("tv", isTelevision(this));
        if (display == null) return data;
        Display.Mode mode = display.getMode();
        data.put("width", mode.getPhysicalWidth()).put("height", mode.getPhysicalHeight())
                .put("hz", mode.getRefreshRate());
        JSONArray hdr = new JSONArray();
        Display.HdrCapabilities capabilities = display.getHdrCapabilities();
        if (capabilities != null) {
            for (int type : capabilities.getSupportedHdrTypes()) {
                switch (type) {
                    case Display.HdrCapabilities.HDR_TYPE_HDR10: hdr.put("HDR10"); break;
                    case Display.HdrCapabilities.HDR_TYPE_HDR10_PLUS: hdr.put("HDR10+"); break;
                    case Display.HdrCapabilities.HDR_TYPE_DOLBY_VISION: hdr.put("Dolby Vision"); break;
                    case Display.HdrCapabilities.HDR_TYPE_HLG: hdr.put("HLG"); break;
                }
            }
            data.put("hdr", hdr);
        }
        return data;
    }

    @Override public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_TV_CONTENTS_MENU) {
            if (!event.isCanceled()) openDownloads(null);
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    @Override public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_TV_CONTENTS_MENU) {
            if (event.getRepeatCount() == 0) event.startTracking();
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override public boolean onKeyLongPress(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU || keyCode == KeyEvent.KEYCODE_TV_CONTENTS_MENU) {
            configureServer();
            return true;
        }
        return super.onKeyLongPress(keyCode, event);
    }

    @Override public void onBackPressed() {
        if (offline != null) {
            finish();
            return;
        }
        web.evaluateJavascript("typeof Lampa !== 'undefined' && Lampa.Controller && (Lampa.Controller.back(), true)", result -> {
            if ("true".equals(result)) return;
            if (web.canGoBack()) web.goBack(); else finish();
        });
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (updates != null && updates.onActivityResult(requestCode)) return;
        if (voiceSearch != null && voiceSearch.onActivityResult(requestCode, resultCode, data)) return;
        if (requestCode != PLAYBACK || resultCode != RESULT_OK || data == null) return;
        String progress = data.getStringExtra(PlayerActivity.PROGRESS);
        if (progress != null) {
            web.evaluateJavascript("window.homecinemaNativeProgress && window.homecinemaNativeProgress("
                    + JSONObject.quote(progress) + ")", null);
        }
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (voiceSearch != null) voiceSearch.onPermissionsResult(requestCode, grantResults);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        state.putString("serverOrigin", origin);
        if (origin != null && offline == null) web.saveState(state);
    }

    @Override protected void onResume() {
        super.onResume();
        if (updates != null) updates.resume();
    }

    @Override protected void onPause() {
        if (voiceSearch != null) voiceSearch.pause();
        if (updates != null) updates.pause();
        super.onPause();
    }

    @Override protected void onDestroy() {
        if (voiceSearch != null) voiceSearch.close();
        if (updates != null) updates.close();
        if (web != null) {
            stopWatchingConnection();
            web.destroy();
        }
        super.onDestroy();
    }

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }
}
