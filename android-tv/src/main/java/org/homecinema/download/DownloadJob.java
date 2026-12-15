package org.homecinema.download;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Environment;
import android.provider.DocumentsContract;
import android.text.TextUtils;

import org.homecinema.ServerOrigin;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;

final class DownloadJob {
    static final String READY = "ready";
    static final String RUNNING = "running";
    static final String PAUSED = "paused";
    static final String ERROR = "error";
    static final String DONE = "done";
    static final String CANCELLING = "cancelling";

    static final class FileSpec {
        final String hash;
        final String index;
        final String name;
        final long size;

        private FileSpec(String hash, String index, String name, long size) {
            this.hash = hash;
            this.index = index;
            this.name = name;
            this.size = size;
        }

        static FileSpec parse(Uri link) {
            if (link == null || !"homecinema-download".equals(link.getScheme())
                    || !"file".equals(link.getEncodedAuthority())) return null;
            String hash = link.getQueryParameter("hash");
            String index = link.getQueryParameter("index");
            String name = link.getQueryParameter("name");
            if (hash == null || !hash.matches("[a-f0-9]{40}")
                    || index == null || !index.matches("[0-9]{1,6}")
                    || name == null || name.length() > 180
                    || !name.matches("(?i)[^\\\\/:*?\"<>|\\p{Cntrl}]+\\.(mkv|mp4|m4v|webm|mov|avi|wmv|mpg|mpeg|ts|m2ts|vob|divx|asf|3gp|rm|rmvb|mts|trp|tp|dat)")) {
                return null;
            }
            try {
                long size = Long.parseLong(link.getQueryParameter("size"));
                return size > 0 ? new FileSpec(hash, index, name, size) : null;
            } catch (NumberFormatException ignored) {
                return null;
            }
        }

        Uri toLink() {
            return new Uri.Builder().scheme("homecinema-download").authority("file")
                    .appendQueryParameter("hash", hash).appendQueryParameter("index", index)
                    .appendQueryParameter("name", name).appendQueryParameter("size", Long.toString(size)).build();
        }

        String downloadUrl(String origin) {
            return Uri.parse(origin).buildUpon()
                    .appendPath("torrserver-download").appendPath(name)
                    .appendQueryParameter("hash", hash).appendQueryParameter("index", index)
                    .appendQueryParameter("size", Long.toString(size)).build().toString();
        }

        boolean sameFile(FileSpec other) {
            return other != null && hash.equals(other.hash) && index.equals(other.index) && size == other.size;
        }

        String mimeType() {
            if (name.toLowerCase(java.util.Locale.ROOT).endsWith(".mkv")) return "video/x-matroska";
            if (name.toLowerCase(java.util.Locale.ROOT).endsWith(".mp4")) return "video/mp4";
            return "application/octet-stream";
        }
    }

    final FileSpec file;
    final String origin;
    final Uri destination;
    final String state;
    final long written;
    final String error;

    private DownloadJob(FileSpec file, String origin, Uri destination, String state, long written, String error) {
        this.file = file;
        this.origin = origin;
        this.destination = destination;
        this.state = state;
        this.written = written;
        this.error = error;
    }

    static SharedPreferences settings(Context context) {
        return context.getSharedPreferences("download", Context.MODE_PRIVATE);
    }

    static File offlineDirectory(Context context) {
        File external = context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
        return external != null ? external : new File(context.getFilesDir(), "offline-downloads");
    }

    private static boolean validDestination(Context context, Uri target) {
        if ("content".equals(target.getScheme())) return true;
        if (!"file".equals(target.getScheme()) || !TextUtils.isEmpty(target.getAuthority())
                || target.getPath() == null) return false;
        try {
            File file = new File(target.getPath()).getCanonicalFile();
            File internal = new File(context.getFilesDir(), "offline-downloads").getCanonicalFile();
            return offlineDirectory(context).getCanonicalFile().equals(file.getParentFile())
                    || internal.equals(file.getParentFile());
        } catch (IOException ignored) {
            return false;
        }
    }

    static DownloadJob read(Context context) {
        SharedPreferences saved = settings(context);
        String link = saved.getString("link", "");
        String path = saved.getString("destination", "");
        FileSpec file = FileSpec.parse(Uri.parse(link));
        String origin = ServerOrigin.parse(saved.getString("origin", ""));
        if (file == null || origin == null || path.isEmpty()) return null;
        Uri target = Uri.parse(path);
        if (!validDestination(context, target)) return null;
        return new DownloadJob(file, origin, target, saved.getString("state", READY),
                saved.getLong("written", 0), saved.getString("error", ""));
    }

    static boolean create(Context context, FileSpec file, Uri destination) {
        String origin = ServerOrigin.get(context);
        if (origin == null || !validDestination(context, destination)) return false;
        return settings(context).edit().putString("link", file.toLink().toString()).putString("origin", origin)
                .putString("destination", destination.toString()).putString("state", READY)
                .putLong("written", 0).remove("error").commit();
    }

    static boolean removePartial(Context context, DownloadJob job) {
        Uri destination = job.destination;
        if (DONE.equals(job.state) || hasCompleted(context, destination)
                || !validDestination(context, destination)) return false;
        try {
            if ("file".equals(destination.getScheme())) {
                File file = new File(destination.getPath());
                return !file.exists() || file.delete();
            }
            if (!DocumentsContract.isDocumentUri(context, destination)) return false;
            if (!DocumentsContract.deleteDocument(context.getContentResolver(), destination)) return false;
        } catch (FileNotFoundException ignored) {
            // The document may already have been deleted before a restart.
        } catch (IllegalArgumentException | SecurityException error) {
            return false;
        }
        try {
            context.getContentResolver().releasePersistableUriPermission(destination,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        } catch (SecurityException ignored) {}
        return true;
    }

    static void clearCurrent(Context context) {
        settings(context).edit().remove("link").remove("destination").remove("state")
                .remove("written").remove("error").remove("origin").apply();
    }

    static JSONArray completed(Context context) {
        try {
            return new JSONArray(settings(context).getString("completed", "[]"));
        } catch (JSONException ignored) {
            return new JSONArray();
        }
    }

    static boolean hasCompleted(Context context, Uri uri) {
        JSONArray files = completed(context);
        for (int i = 0; i < files.length(); i++) {
            JSONObject row = files.optJSONObject(i);
            if (row != null && uri.toString().equals(row.optString("uri"))) return true;
        }
        return false;
    }

    static void complete(Context context, DownloadJob job) {
        JSONArray before = completed(context);
        JSONArray files = new JSONArray();
        try {
            String uri = job.destination.toString();
            files.put(new JSONObject().put("uri", uri).put("name", job.file.name));
            for (int i = 0; i < before.length(); i++) {
                JSONObject entry = before.optJSONObject(i);
                if (entry != null && !uri.equals(entry.optString("uri"))) files.put(entry);
            }
        } catch (JSONException ignored) {
            return;
        }
        settings(context).edit().putString("completed", files.toString()).apply();
    }

    static void update(Context context, String state, long written, String error) {
        settings(context).edit().putString("state", state).putLong("written", written)
                .putString("error", error).apply();
    }
}
