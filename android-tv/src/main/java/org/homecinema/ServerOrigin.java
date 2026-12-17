package org.homecinema;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

public final class ServerOrigin {
    private ServerOrigin() {}

    public static String parse(String value) {
        if (value == null || value.length() > 300) return null;
        try {
            URI url = URI.create(value.trim());
            if (!"https".equalsIgnoreCase(url.getScheme()) || url.getHost() == null
                    || url.getRawUserInfo() != null || url.getRawQuery() != null || url.getRawFragment() != null
                    || !(url.getRawPath().isEmpty() || "/".equals(url.getRawPath()))
                    || !(url.getPort() == -1 || url.getPort() == 443)) return null;
            String host = url.getHost().toLowerCase(Locale.ROOT);
            return "https://" + host;
        } catch (IllegalArgumentException ignored) {
            return null;
        }
    }

    public static boolean matches(String origin, Uri url) {
        if (origin == null || url == null || !"https".equalsIgnoreCase(url.getScheme())) return false;
        String authority = origin.substring("https://".length());
        return authority.equalsIgnoreCase(url.getEncodedAuthority())
                || (authority + ":443").equalsIgnoreCase(url.getEncodedAuthority());
    }

    public static String fromConnectionLink(Uri link) {
        if (link == null || !link.isHierarchical() || !"homecinema".equals(link.getScheme())
                || !"connect".equals(link.getEncodedAuthority()) || link.getFragment() != null
                || (link.getPath() != null && !link.getPath().isEmpty())
                || !link.getQueryParameterNames().equals(java.util.Collections.singleton("server"))
                || link.getQueryParameters("server").size() != 1) return null;
        return parse(link.getQueryParameter("server"));
    }

    public static String get(Context context) {
        String saved = parse(settings(context).getString("origin", ""));
        if (saved != null) return saved;
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                context.getAssets().open("homecinema-server.txt"), StandardCharsets.UTF_8))) {
            return parse(reader.readLine());
        } catch (IOException ignored) {
            return null;
        }
    }

    public static boolean save(Context context, String input) {
        String origin = parse(input);
        return origin != null && settings(context).edit().putString("origin", origin).commit();
    }

    private static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("homecinema-server", Context.MODE_PRIVATE);
    }
}
