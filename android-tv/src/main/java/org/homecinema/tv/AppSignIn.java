package org.homecinema.tv;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.webkit.CookieManager;
import android.webkit.WebView;

import java.util.Objects;
import java.util.regex.Pattern;

final class AppSignIn {
    static final String AGENT = " homecinema_remember";
    private static final String COOKIE = "__Host-HomeCinema";
    private static final String DEVICE_KEY = "deviceKey";
    private static final String DEVICE_OPTIONS = "; Max-Age=31536000; Path=/; Secure; HttpOnly; SameSite=Lax";
    private static final Pattern DEVICE = Pattern.compile("app\\.[A-Za-z0-9_-]{43}");
    private static final Pattern WEB = Pattern.compile("[0-9]{10}\\.[A-Za-z0-9_-]{43}");
    private final Activity activity;
    private final String origin;
    private final String deviceKey;
    private final CookieManager cookies = CookieManager.getInstance();
    private final SharedPreferences preferences;
    private boolean upgrading;

    AppSignIn(Activity activity, String origin) {
        this.activity = activity;
        this.origin = origin;
        this.deviceKey = DEVICE_KEY + "@" + origin;
        // The revocable device key lives in private app data. WebView's cookie can expire independently.
        preferences = activity.getSharedPreferences("homecinema-sign-in", Context.MODE_PRIVATE);
    }

    void restore(Runnable openCatalogue) {
        String remembered = preferences.getString(deviceKey, "");
        if (sessionCookie(cookies.getCookie(origin)).isEmpty()
                && DEVICE.matcher(remembered).matches()) {
            cookies.setCookie(origin, COOKIE + "=" + remembered + DEVICE_OPTIONS, accepted -> {
                if (!activity.isFinishing() && !activity.isDestroyed()) openCatalogue.run();
            });
        } else {
            openCatalogue.run();
        }
    }

    void onPageFinished(WebView web) {
        String token = sessionCookie(cookies.getCookie(origin));
        remember(token);
        if (upgrading || !WEB.matcher(token).matches()) return;
        upgrading = true;
        web.evaluateJavascript("(function(){fetch('/homecinema-login',{method:'POST',"
                + "headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'remember=1'})"
                + ".catch(function(){}).finally(function(){HomeCinemaNative.postMessage("
                + "'{\"action\":\"signInUpdated\"}');});})()", null);
    }

    void signInUpdated() {
        // A cookie update, not a value supplied by script, determines what is persisted.
        remember(sessionCookie(cookies.getCookie(origin)));
    }

    private void remember(String token) {
        String current = DEVICE.matcher(token).matches() ? token : null;
        if (Objects.equals(preferences.getString(deviceKey, null), current)) return;
        preferences.edit().putString(deviceKey, current).apply();
    }

    private static String sessionCookie(String header) {
        if (header != null) {
            for (String cookie : header.split(";")) {
                String value = cookie.trim();
                if (value.startsWith(COOKIE + "=")) return value.substring(COOKIE.length() + 1);
            }
        }
        return "";
    }
}
