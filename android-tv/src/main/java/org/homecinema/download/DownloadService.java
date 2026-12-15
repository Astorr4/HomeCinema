package org.homecinema.download;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.text.format.Formatter;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public final class DownloadService extends Service {
    static final String PAUSE = "org.homecinema.download.PAUSE";
    static final String CANCEL = "org.homecinema.download.CANCEL";
    static final String DESTINATION = "destination";
    private static final String CHANNEL = "downloads";
    private static final int NOTICE = 1;
    private static final Pattern RANGE = Pattern.compile("bytes ([0-9]+)-([0-9]+)/([0-9]+)");
    static volatile boolean busy;
    static volatile boolean cancelling;
    private final Handler main = new Handler(Looper.getMainLooper());
    private volatile boolean paused;
    private volatile HttpURLConnection connection;
    private volatile long written;
    private long lastUpdate;
    private Thread transferThread;

    @Override public IBinder onBind(Intent intent) {
        return null;
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? null : intent.getAction();
        if (PAUSE.equals(action)) {
            pause();
            if (!busy) stopSelf();
            return START_NOT_STICKY;
        }
        if (CANCEL.equals(action)) {
            DownloadJob job = DownloadJob.read(this);
            if (!cancelling && job != null && !DownloadJob.DONE.equals(job.state)
                    && job.destination.toString().equals(intent.getStringExtra(DESTINATION))) {
                beginCancellation(job);
            } else if (!busy) stopSelf();
            return START_NOT_STICKY;
        }
        if (busy) return START_NOT_STICKY;
        DownloadJob job = DownloadJob.read(this);
        if (job == null || DownloadJob.DONE.equals(job.state)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        written = job.written;
        if (DownloadJob.CANCELLING.equals(job.state)) {
            beginCancellation(job);
            return START_NOT_STICKY;
        }
        paused = false;
        notifications().createNotificationChannel(new NotificationChannel(
                CHANNEL, "Загрузки HomeCinema", NotificationManager.IMPORTANCE_LOW));
        startForeground(NOTICE, notification(job, "Подключение", true));
        busy = true;
        DownloadJob.update(this, DownloadJob.RUNNING, written, "");
        transferThread = new Thread(() -> run(job), "homecinema-download");
        transferThread.start();
        return START_NOT_STICKY;
    }

    private void beginCancellation(DownloadJob job) {
        cancelling = true;
        if (busy) {
            pause();
        } else {
            busy = true;
            written = job.written;
            discard(job);
        }
    }

    private void pause() {
        paused = true;
        HttpURLConnection active = connection;
        if (active != null) active.disconnect();
        if (transferThread != null) transferThread.interrupt();
    }

    @Override public void onTimeout(int startId, int foregroundServiceType) {
        pause();
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override public void onDestroy() {
        pause();
        super.onDestroy();
    }

    private void run(DownloadJob job) {
        String state = DownloadJob.PAUSED;
        String message = "";
        try {
            ParcelFileDescriptor descriptor = getContentResolver().openFileDescriptor(job.destination, "rw");
            if (descriptor == null) throw new IOException("Хранилище недоступно");
            try (ParcelFileDescriptor.AutoCloseOutputStream output =
                         new ParcelFileDescriptor.AutoCloseOutputStream(descriptor)) {
                FileChannel file = output.getChannel();
                written = file.size();
                if (written > job.file.size) throw new IOException("Файл в папке назначения изменился");
                file.position(written);
                for (int attempt = 0; !paused && written < job.file.size; attempt++) {
                    try {
                        transfer(job, file);
                    } catch (HttpFailure failure) {
                        if (!failure.retryable || attempt >= 3) throw failure;
                        retryDelay(attempt);
                    } catch (IOException failure) {
                        if (paused) break;
                        if (attempt >= 3) throw failure;
                        notifications().notify(NOTICE, notification(job, "Восстанавливаю соединение", true));
                        retryDelay(attempt);
                    }
                }
                if (!paused && written == job.file.size) {
                    file.force(true);
                    state = DownloadJob.DONE;
                }
            }
        } catch (IOException | SecurityException error) {
            if (!paused) {
                state = DownloadJob.ERROR;
                message = error instanceof HttpFailure ? error.getMessage()
                        : "Проверь соединение и доступное место, затем нажми «Продолжить».";
            }
        }
        String result = state;
        String error = message;
        main.post(() -> finishTransfer(job, result, error));
    }

    private static void retryDelay(int attempt) {
        try {
            Thread.sleep(1200L << attempt);
        } catch (InterruptedException ignored) {
            // pause() wakes the retry immediately.
        }
    }

    private void finishTransfer(DownloadJob job, String state, String error) {
        transferThread = null;
        boolean done = DownloadJob.DONE.equals(state);
        if (cancelling && !done) {
            discard(job);
            return;
        }
        if (done) DownloadJob.complete(this, job);
        DownloadJob.update(this, state, written, error);
        finishService();
        notifications().notify(NOTICE, notification(job,
                done ? "Файл готов к офлайн-просмотру" : "Загрузка ждёт продолжения", false));
    }

    private void discard(DownloadJob job) {
        DownloadJob.update(this, DownloadJob.CANCELLING, written, "");
        new Thread(() -> {
            boolean removed = DownloadJob.removePartial(this, job);
            main.post(() -> {
                if (removed) DownloadJob.clearCurrent(this);
                else DownloadJob.update(this, DownloadJob.ERROR, written,
                        "Загрузка остановлена. Не удалось удалить неполный файл.");
                finishService();
                notifications().cancel(NOTICE);
            });
        }, "homecinema-cancel").start();
    }

    private void finishService() {
        stopForeground(STOP_FOREGROUND_REMOVE);
        busy = false;
        cancelling = false;
        stopSelf();
    }

    private void transfer(DownloadJob job, FileChannel file) throws IOException {
        HttpURLConnection http = (HttpURLConnection) new URL(job.file.downloadUrl(job.origin)).openConnection();
        connection = http;
        try {
            http.setInstanceFollowRedirects(false);
            http.setConnectTimeout(15000);
            http.setReadTimeout(35000);
            http.setRequestProperty("Accept-Encoding", "identity");
            http.setRequestProperty("Range", "bytes=" + written + "-");
            if (paused) return;
            int status = http.getResponseCode();
            if (status == HttpURLConnection.HTTP_PARTIAL) {
                String header = http.getHeaderField("Content-Range");
                Matcher range = RANGE.matcher(header == null ? "" : header);
                if (!range.matches() || number(range.group(1)) != written
                        || number(range.group(2)) != job.file.size - 1
                        || number(range.group(3)) != job.file.size) {
                    throw new HttpFailure("Сервер вернул другой диапазон файла", false);
                }
            } else if (status == HttpURLConnection.HTTP_OK && written == 0) {
                if (number(http.getHeaderField("Content-Length")) != job.file.size) {
                    throw new HttpFailure("Размер ответа отличается от выбранного файла", false);
                }
            } else {
                throw new HttpFailure(status == 200 ? "Сервер не подтвердил докачку"
                        : "HomeCinema ответил HTTP " + status, status >= 500);
            }
            byte[] buffer = new byte[128 * 1024];
            try (InputStream stream = http.getInputStream()) {
                while (!paused && written < job.file.size) {
                    int count = stream.read(buffer, 0, (int) Math.min(buffer.length, job.file.size - written));
                    if (count < 0) throw new EOFException();
                    ByteBuffer chunk = ByteBuffer.wrap(buffer, 0, count);
                    while (chunk.hasRemaining()) written += file.write(chunk);
                    if (SystemClock.elapsedRealtime() - lastUpdate >= 900) {
                        lastUpdate = SystemClock.elapsedRealtime();
                        DownloadJob.update(this, DownloadJob.RUNNING, written, "");
                        notifications().notify(NOTICE, notification(job, null, true));
                    }
                }
            }
        } finally {
            connection = null;
            http.disconnect();
        }
    }

    private static long number(String number) {
        try {
            return Long.parseLong(number);
        } catch (NumberFormatException ignored) {
            return -1;
        }
    }

    private NotificationManager notifications() {
        return getSystemService(NotificationManager.class);
    }

    private Notification notification(DownloadJob job, String text, boolean active) {
        int flags = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        Intent status = new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP);
        Notification.Builder builder = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download)
                .setContentTitle(job.file.name)
                .setContentText(text != null ? text : Formatter.formatFileSize(this, written)
                        + " / " + Formatter.formatFileSize(this, job.file.size))
                .setContentIntent(PendingIntent.getActivity(this, 0, status, flags))
                .setOnlyAlertOnce(true)
                .setOngoing(active)
                .setAutoCancel(!active);
        if (active) {
            Intent pause = new Intent(this, DownloadService.class).setAction(PAUSE);
            builder.addAction(new Notification.Action.Builder(null, "Пауза",
                    PendingIntent.getService(this, 1, pause, flags)).build());
            builder.setProgress(100, (int) Math.min(100, written * 100.0 / job.file.size), false);
        }
        return builder.build();
    }

    private static final class HttpFailure extends IOException {
        final boolean retryable;

        HttpFailure(String message, boolean retryable) {
            super(message);
            this.retryable = retryable;
        }
    }
}
