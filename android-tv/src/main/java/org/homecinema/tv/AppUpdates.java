package org.homecinema.tv;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;
import android.webkit.CookieManager;
import android.widget.Button;
import android.widget.Toast;

import androidx.core.content.FileProvider;
import androidx.core.content.pm.PackageInfoCompat;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.DigestOutputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.function.IntConsumer;

final class AppUpdates {
    static final String PUBLIC_UPDATES = "/homecinema-updates/";
    private static final String TAG = "HomeCinemaUpdates";
    private static final long MAX_APK = 128L * 1024 * 1024;
    private static final long CHECK_INTERVAL_MS = 60 * 60 * 1000;
    private static final int INSTALL_PERMISSION = 2;
    private static final int INSTALL_APK = 3;

    private final Activity activity;
    private final String origin;
    private final String updateDirectory;
    private final String manifestPath;
    private final File directory;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final long installedVersion;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable periodicCheck = this::scheduleCheck;
    private final String resultAction;
    private final BroadcastReceiver installResults = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (resultAction.equals(intent.getAction())) onInstallStatus(intent);
        }
    };
    private boolean resumed;
    private boolean closed;
    private boolean checking;
    private String checkedCookie;
    private long nextCheck;
    private long shownVersion;
    private Offer offer;
    private AlertDialog dialog;
    private Future<?> download;
    private int downloadAttempt;
    private File ready;
    private File installing;
    private volatile int installSession = -1;
    private Intent confirmation;
    private boolean receiverRegistered;

    AppUpdates(Activity activity, String origin) {
        this.activity = activity;
        this.origin = origin;
        updateDirectory = activity.getPackageName().equals("org.homecinema.tv.server")
                ? "/homecinema-server-updates/" : PUBLIC_UPDATES;
        manifestPath = updateDirectory + "latest.json";
        resultAction = activity.getPackageName() + ".UPDATE_RESULT";
        directory = new File(activity.getCacheDir(), "updates");
        long version = Long.MAX_VALUE;
        try {
            version = PackageInfoCompat.getLongVersionCode(
                    activity.getPackageManager().getPackageInfo(activity.getPackageName(), 0));
        } catch (PackageManager.NameNotFoundException ignored) {
            // A check needs the installed version.
        }
        installedVersion = version;
        worker.execute(this::pruneCache);
    }

    void resume() {
        resumed = true;
        showIfReady();
        main.removeCallbacks(periodicCheck);
        scheduleCheck();
    }

    void pause() {
        resumed = false;
        main.removeCallbacks(periodicCheck);
    }

    private void scheduleCheck() {
        if (closed || !resumed) return;
        check();
        main.postDelayed(periodicCheck, 60_000);
    }

    void check() {
        if (closed || checking || !resumed || download != null || installing != null) return;
        String cookie = cookie(manifestPath);
        if (cookie == null || cookie.isEmpty()) return;
        if (cookie.equals(checkedCookie) && SystemClock.elapsedRealtime() < nextCheck) return;
        checking = true;
        checkedCookie = cookie;
        nextCheck = SystemClock.elapsedRealtime() + 60_000;
        worker.execute(() -> {
            Offer latest = null;
            boolean success = false;
            try {
                latest = latest(cookie);
                success = true;
            } catch (IOException | JSONException ignored) {
                // The catalogue remains usable while the release endpoint is unreachable.
            }
            Offer found = latest;
            boolean checked = success;
            activity.runOnUiThread(() -> {
                checking = false;
                if (closed) return;
                if (checked) nextCheck = SystemClock.elapsedRealtime() + CHECK_INTERVAL_MS;
                if (!cookie.equals(cookie(manifestPath))) {
                    check();
                    return;
                }
                if (checked) offer = found != null && found.versionCode > installedVersion ? found : null;
                showIfReady();
            });
        });
    }

    private void showIfReady() {
        if (!resumed || closed || activity.isFinishing() || dialog != null) return;
        if (confirmation != null) {
            Intent pending = confirmation;
            confirmation = null;
            try {
                activity.startActivity(pending);
            } catch (ActivityNotFoundException | SecurityException ignored) {
                finishInstall();
                toast("Android не смог открыть установщик HomeCinema.");
            }
            return;
        }
        if (installing != null || download != null) return;
        if (ready != null) {
            launchInstaller();
        } else if (offer != null && offer.versionCode != shownVersion) {
            Offer update = offer;
            shownVersion = update.versionCode;
            if (activity.getPackageManager().canRequestPackageInstalls()) {
                beginDownload(update);
                return;
            }
            show(new AlertDialog.Builder(activity)
                    .setTitle("Доступна HomeCinema " + update.versionName)
                    .setMessage("Скачайте новую версию. Android попросит подтвердить установку.")
                    .setNegativeButton("Позже", null)
                    .setPositiveButton("Обновить", (d, which) -> activity.getWindow().getDecorView()
                            .post(() -> requestInstall(update))));
        }
    }

    private void requestInstall(Offer update) {
        if (closed || activity.isFinishing()) return;
        offer = update;
        if (activity.getPackageManager().canRequestPackageInstalls()) {
            beginDownload(update);
            return;
        }
        show(new AlertDialog.Builder(activity).setTitle("Разрешение на установку")
                .setMessage("В настройках Android разрешите HomeCinema устанавливать обновления. Затем вернитесь в приложение.")
                .setNegativeButton("Позже", null)
                .setPositiveButton("Открыть настройки", (d, which) -> {
                    Intent settings = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + activity.getPackageName()));
                    try {
                        activity.startActivityForResult(settings, INSTALL_PERMISSION);
                    } catch (ActivityNotFoundException | SecurityException ignored) {
                        toast("Эта версия Android не позволяет открыть настройки установки.");
                    }
                }));
    }

    boolean onActivityResult(int requestCode) {
        if (requestCode == INSTALL_PERMISSION) {
            if (offer != null && activity.getPackageManager().canRequestPackageInstalls()) beginDownload(offer);
            return true;
        }
        if (requestCode == INSTALL_APK) {
            finishInstall();
            return true;
        }
        return false;
    }

    private void beginDownload(Offer update) {
        if (download != null || closed) return;
        String cookie = cookie(update.path(updateDirectory));
        int attempt = ++downloadAttempt;
        AlertDialog progress = show(new AlertDialog.Builder(activity).setTitle("Обновление HomeCinema")
                .setMessage(downloadMessage(0))
                .setNegativeButton("Отмена", (d, which) -> cancelDownload()));
        progress.setOnCancelListener(d -> cancelDownload());
        download = worker.submit(() -> {
            File apk = null;
            try {
                apk = download(update, cookie, percent -> activity.runOnUiThread(() -> {
                    if (!closed && attempt == downloadAttempt && progress.isShowing()) {
                        progress.setMessage(downloadMessage(percent));
                    }
                }));
            } catch (IOException | PackageManager.NameNotFoundException | SecurityException ignored) {
                // A failed download never reaches the installer.
            }
            File result = apk;
            activity.runOnUiThread(() -> {
                if (closed || attempt != downloadAttempt) {
                    if (result != null) result.delete();
                    return;
                }
                download = null;
                if (dialog == progress) dialog = null;
                progress.dismiss();
                if (result != null) {
                    ready = result;
                    showIfReady();
                } else if (resumed && !activity.isFinishing()) {
                    show(new AlertDialog.Builder(activity).setTitle("Обновление не скачано")
                            .setMessage("Проверьте подключение и вход в HomeCinema, затем повторите попытку.")
                            .setNegativeButton("Позже", null)
                            .setPositiveButton("Повторить", (d, which) -> activity.getWindow().getDecorView()
                                    .post(() -> requestInstall(update))));
                }
            });
        });
    }

    private static String downloadMessage(int percent) {
        return percent == 100 ? "Загружено 100%. Проверяем APK…" : "Скачиваем обновление… " + percent + "%";
    }

    private void cancelDownload() {
        downloadAttempt++;
        if (download != null) download.cancel(true);
        download = null;
    }

    private void launchInstaller() {
        File apk = ready;
        ready = null;
        if (Build.VERSION.SDK_INT < 31) {
            launchLegacyInstaller(apk);
            return;
        }
        installing = apk;
        try {
            if (!receiverRegistered) {
                IntentFilter filter = new IntentFilter(resultAction);
                if (Build.VERSION.SDK_INT >= 33) {
                    activity.registerReceiver(installResults, filter, resultAction, null, Context.RECEIVER_NOT_EXPORTED);
                } else {
                    activity.registerReceiver(installResults, filter, resultAction, null);
                }
                receiverRegistered = true;
            }
            PendingIntent result = PendingIntent.getBroadcast(activity, 0,
                    new Intent(resultAction).setPackage(activity.getPackageName()), PendingIntent.FLAG_MUTABLE);
            worker.execute(() -> stageInstall(apk, result));
        } catch (IllegalArgumentException | SecurityException ignored) {
            launchLegacyInstaller(apk);
        }
    }

    private void stageInstall(File apk, PendingIntent result) {
        PackageInstaller installer = activity.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(activity.getPackageName());
        params.setSize(apk.length());
        params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
        int id = -1;
        try {
            id = installer.createSession(params);
            installSession = id;
            try (PackageInstaller.Session session = installer.openSession(id)) {
                try (InputStream input = new java.io.FileInputStream(apk);
                        OutputStream output = session.openWrite("base.apk", 0, apk.length())) {
                    if (copy(input, output, apk.length(), null) != apk.length()) {
                        throw new IOException("Incomplete APK in install session");
                    }
                    session.fsync(output);
                }
                session.commit(result.getIntentSender());
            }
        } catch (IOException | RuntimeException error) {
            Log.w(TAG, "Could not stage APK in PackageInstaller", error);
            // Abandoning a session also sends a result. It must not delete the file used by the fallback.
            installSession = -1;
            if (id >= 0) {
                try { installer.abandonSession(id); } catch (RuntimeException alreadyClosed) { }
            }
            activity.runOnUiThread(() -> {
                if (closed) apk.delete();
                else if (resumed) launchLegacyInstaller(apk);
                else {
                    installing = null;
                    ready = apk;
                }
            });
        }
    }

    private void onInstallStatus(Intent result) {
        if (installing == null || closed || installSession < 0
                || result.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1) != installSession) return;
        int status = result.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            confirmation = result.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirmation != null) {
                showIfReady();
                return;
            }
        }
        finishInstall();
        if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
            toast("Android не смог установить обновление HomeCinema.");
        }
    }

    private void finishInstall() {
        confirmation = null;
        installSession = -1;
        if (installing != null) installing.delete();
        installing = null;
    }

    private void launchLegacyInstaller(File apk) {
        try {
            Uri uri = FileProvider.getUriForFile(activity, activity.getPackageName() + ".updates", apk);
            Intent install = new Intent(Intent.ACTION_INSTALL_PACKAGE, uri)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    .putExtra(Intent.EXTRA_RETURN_RESULT, true);
            activity.startActivityForResult(install, INSTALL_APK);
            installing = apk;
        } catch (ActivityNotFoundException | SecurityException | IllegalArgumentException ignored) {
            apk.delete();
            installing = null;
            toast("Android не смог открыть установщик HomeCinema.");
        }
    }

    private AlertDialog show(AlertDialog.Builder builder) {
        AlertDialog next = builder.create();
        dialog = next;
        next.setOnDismissListener(d -> { if (dialog == next) dialog = null; });
        next.show();
        Button focus = next.getButton(AlertDialog.BUTTON_POSITIVE);
        if (focus == null || !focus.isShown()) focus = next.getButton(AlertDialog.BUTTON_NEGATIVE);
        if (focus != null) focus.requestFocus();
        return next;
    }

    private void toast(String message) {
        Toast.makeText(activity, message, Toast.LENGTH_LONG).show();
    }

    private String cookie(String path) {
        return CookieManager.getInstance().getCookie(origin + path);
    }

    private Offer latest(String cookie) throws IOException, JSONException {
        HttpURLConnection http = connect(manifestPath, cookie);
        try {
            requireOk(http);
            try (InputStream input = http.getInputStream(); ByteArrayOutputStream buffer = new ByteArrayOutputStream()) {
                copy(input, buffer, 4096, null);
                return Offer.parse(new JSONObject(new String(buffer.toByteArray(), StandardCharsets.UTF_8)));
            }
        } finally {
            http.disconnect();
        }
    }

    private File download(Offer update, String cookie, IntConsumer onProgress)
            throws IOException, PackageManager.NameNotFoundException {
        if (cookie == null || cookie.isEmpty()) throw new IOException("Missing session");
        if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("Update cache unavailable");
        HttpURLConnection http = connect(update.path(updateDirectory), cookie);
        File apk = null;
        boolean verified = false;
        try {
            requireOk(http);
            long length = http.getContentLengthLong();
            if (length != -1 && length != update.size) throw new IOException("Unexpected APK length");
            apk = File.createTempFile("update-", ".apk", directory);
            MessageDigest digest = sha256();
            try (InputStream input = http.getInputStream();
                    DigestOutputStream output = new DigestOutputStream(new FileOutputStream(apk), digest)) {
                if (copy(input, output, update.size, onProgress) != update.size) throw new IOException("Incomplete APK");
            }
            if (!update.sha256.equals(hex(digest.digest()))) throw new IOException("Unexpected APK checksum");
            verifyPackage(apk, update);
            verified = true;
            return apk;
        } finally {
            http.disconnect();
            if (!verified && apk != null) apk.delete();
        }
    }

    private void verifyPackage(File apk, Offer offer) throws IOException, PackageManager.NameNotFoundException {
        PackageManager manager = activity.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo archive = manager.getPackageArchiveInfo(apk.getAbsolutePath(), flags);
        PackageInfo installed = manager.getPackageInfo(activity.getPackageName(), flags);
        if (archive == null || !installed.packageName.equals(archive.packageName)
                || PackageInfoCompat.getLongVersionCode(archive) != offer.versionCode
                || offer.versionCode <= PackageInfoCompat.getLongVersionCode(installed)
                || !sameSigners(signers(installed), signers(archive))) {
            throw new IOException("APK is not an update to this installation");
        }
    }

    @SuppressWarnings("deprecation")
    private static Signature[] signers(PackageInfo info) {
        if (Build.VERSION.SDK_INT < 28) return info.signatures;
        return info.signingInfo == null ? null : info.signingInfo.getApkContentsSigners();
    }

    static boolean sameSigners(Signature[] installed, Signature[] candidate) {
        return installed != null && installed.length > 0 && candidate != null
                && new HashSet<>(Arrays.asList(installed)).equals(new HashSet<>(Arrays.asList(candidate)));
    }

    private HttpURLConnection connect(String path, String cookie) throws IOException {
        HttpURLConnection http = (HttpURLConnection) new URL(origin + path).openConnection();
        http.setInstanceFollowRedirects(false);
        http.setConnectTimeout(8_000);
        http.setReadTimeout(15_000);
        http.setUseCaches(false);
        http.setRequestProperty("Accept-Encoding", "identity");
        http.setRequestProperty("Cookie", cookie);
        return http;
    }

    private static void requireOk(HttpURLConnection http) throws IOException {
        if (http.getResponseCode() != HttpURLConnection.HTTP_OK) throw new IOException("Update request failed");
    }

    static long copy(InputStream input, OutputStream output, long limit, IntConsumer onProgress) throws IOException {
        byte[] buffer = new byte[32 * 1024];
        long bytes = 0;
        int lastPercent = 0;
        for (int count; (count = input.read(buffer)) != -1;) {
            if (Thread.currentThread().isInterrupted() || count > limit - bytes) {
                throw new IOException("Transfer interrupted or too large");
            }
            output.write(buffer, 0, count);
            bytes += count;
            if (onProgress != null && bytes < limit) {
                int percent = (int) (bytes * 100 / limit);
                if (percent > lastPercent) {
                    lastPercent = percent;
                    onProgress.accept(percent);
                }
            }
        }
        if (Thread.currentThread().isInterrupted()) throw new IOException("Transfer interrupted");
        if (onProgress != null && bytes == limit) onProgress.accept(100);
        return bytes;
    }

    private static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }

    private static String hex(byte[] digest) {
        StringBuilder text = new StringBuilder(digest.length * 2);
        for (byte b : digest) text.append(Character.forDigit((b & 0xf0) >>> 4, 16))
                .append(Character.forDigit(b & 0x0f, 16));
        return text.toString();
    }

    private void pruneCache() {
        File[] files = directory.listFiles();
        if (files == null) return;
        long cutoff = System.currentTimeMillis() - 24 * CHECK_INTERVAL_MS;
        for (File file : files) {
            if (file.getName().startsWith("update-") && file.lastModified() < cutoff) file.delete();
        }
    }

    void close() {
        closed = true;
        main.removeCallbacks(periodicCheck);
        if (receiverRegistered) activity.unregisterReceiver(installResults);
        cancelDownload();
        worker.shutdownNow();
        if (dialog != null) dialog.dismiss();
        if (ready != null) ready.delete();
    }

    static final class Offer {
        final long versionCode;
        final String versionName;
        final long size;
        final String sha256;

        private Offer(long versionCode, String versionName, long size, String sha256) {
            this.versionCode = versionCode;
            this.versionName = versionName;
            this.size = size;
            this.sha256 = sha256;
        }

        static Offer parse(JSONObject data) throws JSONException {
            long version = integer(data, "versionCode");
            long size = integer(data, "size");
            String name = data.getString("versionName");
            String digest = data.getString("sha256").toLowerCase(Locale.ROOT);
            if (version < 1 || size < 1 || size > MAX_APK || !name.matches("[A-Za-z0-9][A-Za-z0-9._+-]{0,39}")
                    || !digest.matches("[a-f0-9]{64}")) throw new JSONException("Invalid update metadata");
            return new Offer(version, name, size, digest);
        }

        private static long integer(JSONObject data, String field) throws JSONException {
            Object value = data.get(field);
            if (!(value instanceof Integer) && !(value instanceof Long)) throw new JSONException("Invalid " + field);
            return ((Number) value).longValue();
        }

        String path(String directory) {
            return directory + versionCode + ".apk";
        }
    }
}
