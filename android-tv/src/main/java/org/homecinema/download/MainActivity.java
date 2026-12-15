package org.homecinema.download;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.TextUtils;
import android.text.format.Formatter;
import android.view.View;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import org.homecinema.ServerOrigin;
import org.homecinema.ui.HomeCinemaUi;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;

import static org.homecinema.ui.HomeCinemaUi.Action.DESTRUCTIVE;
import static org.homecinema.ui.HomeCinemaUi.Action.PRIMARY;
import static org.homecinema.ui.HomeCinemaUi.Action.SECONDARY;

public final class MainActivity extends Activity {
    private static final int CREATE_FILE = 1;
    private final Handler main = new Handler(Looper.getMainLooper());
    private DownloadJob.FileSpec pending;
    private TextView name;
    private TextView details;
    private ProgressBar progress;
    private Button primary;
    private Button open;
    private Button cancel;
    private TextView errorText;
    private String offlinePlayer;

    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            render();
            main.postDelayed(this, 750);
        }
    };

    @Override public void onCreate(Bundle restored) {
        super.onCreate(restored);
        try {
            Bundle metadata = getPackageManager().getApplicationInfo(getPackageName(),
                    PackageManager.GET_META_DATA).metaData;
            if (metadata != null) offlinePlayer = metadata.getString("homecinema.offline_player");
        } catch (PackageManager.NameNotFoundException ignored) {}
        LinearLayout layout = HomeCinemaUi.column(this);
        HomeCinemaUi.row(layout, HomeCinemaUi.text(this, "Загрузки", 28, HomeCinemaUi.TEXT, true), 0);
        if (offlinePlayer != null) {
            Button library = HomeCinemaUi.button(this, "Скачанные файлы", SECONDARY);
            library.setOnClickListener(v -> showCompleted());
            HomeCinemaUi.row(layout, library, 16);
        }

        LinearLayout card = HomeCinemaUi.panel(this);
        HomeCinemaUi.row(layout, card, 16);
        name = HomeCinemaUi.text(this, "", 18, HomeCinemaUi.TEXT, true);
        name.setMaxLines(3);
        name.setEllipsize(TextUtils.TruncateAt.END);
        HomeCinemaUi.row(card, name, 0);
        details = HomeCinemaUi.text(this, "", 14, HomeCinemaUi.MUTED, false);
        HomeCinemaUi.row(card, details, 8);
        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);
        progress.setProgressTintList(ColorStateList.valueOf(HomeCinemaUi.ACCENT));
        progress.setProgressBackgroundTintList(ColorStateList.valueOf(0xff51565d));
        HomeCinemaUi.row(card, progress, 10);
        errorText = HomeCinemaUi.text(this, "", 14, HomeCinemaUi.DANGER, false);
        HomeCinemaUi.row(card, errorText, 8);
        errorText.setVisibility(View.GONE);
        primary = HomeCinemaUi.button(this, "Пауза", PRIMARY);
        HomeCinemaUi.row(card, primary, 14);
        cancel = HomeCinemaUi.button(this, "Отменить загрузку", DESTRUCTIVE);
        HomeCinemaUi.row(card, cancel, 8);
        open = HomeCinemaUi.button(this, "Смотреть", PRIMARY);
        HomeCinemaUi.row(card, open, 14);

        Button back = HomeCinemaUi.button(this, "Назад", SECONDARY);
        back.setOnClickListener(v -> finish());
        HomeCinemaUi.row(layout, back, 16);
        ScrollView page = HomeCinemaUi.page(this, layout, false);
        setContentView(page);
        HomeCinemaUi.fitWindow(this, page, false);
        if (restored != null && restored.containsKey("pending")) {
            pending = DownloadJob.FileSpec.parse(Uri.parse(restored.getString("pending")));
        } else if (restored == null) handle(getIntent());
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handle(intent);
    }

    @Override protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        if (pending != null) state.putString("pending", pending.toLink().toString());
    }

    @Override protected void onStart() {
        super.onStart();
        DownloadJob job = DownloadJob.read(this);
        if (job != null && DownloadJob.CANCELLING.equals(job.state) && !DownloadService.busy) {
            cancelDownload(job);
        }
        refresh.run();
    }

    @Override protected void onStop() {
        main.removeCallbacks(refresh);
        super.onStop();
    }

    private void handle(Intent intent) {
        if (!Intent.ACTION_VIEW.equals(intent.getAction())) return;
        DownloadJob.FileSpec file = DownloadJob.FileSpec.parse(intent.getData());
        if (file == null) {
            toast("Ссылка HomeCinema недействительна");
            return;
        }
        DownloadJob previous = DownloadJob.read(this);
        if (DownloadService.busy) {
            toast("Текущая загрузка ещё выполняется");
        } else if (previous != null && !DownloadJob.DONE.equals(previous.state)) {
            if (previous.origin.equals(ServerOrigin.get(this)) && file.sameFile(previous.file)) return;
            new AlertDialog.Builder(this).setTitle("Открыть другую загрузку?")
                    .setMessage("Частично скачанный файл останется в своей папке.")
                    .setNegativeButton("Назад", null)
                    .setPositiveButton("Выбрать папку", (dialog, button) -> choose(file))
                    .show();
        } else choose(file);
    }

    private void choose(DownloadJob.FileSpec file) {
        pending = file;
        Intent picker = new Intent(Intent.ACTION_CREATE_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType(file.mimeType())
                .putExtra(Intent.EXTRA_TITLE, file.name)
                .putExtra(Intent.EXTRA_LOCAL_ONLY, true)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                        | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        try {
            startActivityForResult(picker, CREATE_FILE);
        } catch (ActivityNotFoundException error) {
            pending = null;
            if (offlinePlayer == null) {
                toast("Системный выбор папки недоступен");
                return;
            }
            new AlertDialog.Builder(this).setTitle("Сохранить в HomeCinema?")
                    .setMessage("На приставке нет системного выбора папки. Видео можно будет открыть офлайн в разделе «Загрузки».")
                    .setPositiveButton("Сохранить", (dialog, button) -> saveOffline(file))
                    .setNegativeButton("Отмена", null).show();
        }
    }

    private void saveOffline(DownloadJob.FileSpec file) {
        File directory = DownloadJob.offlineDirectory(this);
        try {
            if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("Missing download folder");
            int dot = file.name.lastIndexOf('.');
            File destination = new File(directory, file.name);
            for (int suffix = 2; !destination.createNewFile(); suffix++) {
                destination = new File(directory, file.name.substring(0, dot)
                        + " (" + suffix + ")" + file.name.substring(dot));
            }
            if (!rememberDownload(file, Uri.fromFile(destination))) destination.delete();
        } catch (IOException | SecurityException error) {
            toast("Не удалось создать файл. Проверьте свободное место.");
        }
    }

    @Override protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != CREATE_FILE) return;
        DownloadJob.FileSpec file = pending;
        pending = null;
        if (resultCode != RESULT_OK || data == null || data.getData() == null || file == null) return;
        Uri destination = data.getData();
        try {
            getContentResolver().takePersistableUriPermission(destination,
                    Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            rememberDownload(file, destination);
        } catch (SecurityException error) {
            toast("Выбери папку во внутренней памяти или на SD-карте");
        }
    }

    private boolean rememberDownload(DownloadJob.FileSpec file, Uri destination) {
        if (DownloadService.busy) {
            toast("Текущая загрузка ещё завершается");
            return false;
        }
        DownloadJob previous = DownloadJob.read(this);
        if (!DownloadJob.create(this, file, destination)) {
            toast("Не удалось сохранить загрузку");
            return false;
        }
        if (previous != null && "content".equals(previous.destination.getScheme())
                && !previous.destination.equals(destination) && (offlinePlayer == null
                || !DownloadJob.hasCompleted(this, previous.destination))) {
            try {
                getContentResolver().releasePersistableUriPermission(previous.destination,
                        Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            } catch (SecurityException ignored) {}
        }
        startDownload();
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED
                && !DownloadJob.settings(this).getBoolean("askedNotifications", false)) {
            DownloadJob.settings(this).edit().putBoolean("askedNotifications", true).apply();
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 2);
        }
        return true;
    }

    private void showCompleted() {
        JSONArray saved = DownloadJob.completed(this);
        ArrayList<String> names = new ArrayList<>();
        ArrayList<Uri> uris = new ArrayList<>();
        for (int i = 0; i < saved.length(); i++) {
            JSONObject item = saved.optJSONObject(i);
            if (item != null && item.has("uri") && item.has("name")) {
                names.add(item.optString("name"));
                uris.add(Uri.parse(item.optString("uri")));
            }
        }
        if (names.isEmpty()) {
            toast("Скачанных файлов пока нет.");
            return;
        }
        new AlertDialog.Builder(this).setTitle("Скачанные файлы")
                .setItems(names.toArray(new String[0]), (dialog, index) ->
                        playOffline(uris.get(index), names.get(index)))
                .setNegativeButton("Назад", null).show();
    }

    private void playOffline(Uri uri, String title) {
        startActivity(new Intent().setClassName(getPackageName(), offlinePlayer)
                .putExtra("offlineUri", uri.toString()).putExtra("offlineTitle", title));
    }

    private void startDownload() {
        try {
            startForegroundService(new Intent(this, DownloadService.class));
        } catch (IllegalStateException error) {
            toast("Открой загрузчик и нажми «Продолжить»");
        }
    }

    private void confirmCancel(DownloadJob job) {
        new AlertDialog.Builder(this).setTitle("Отменить загрузку?")
                .setMessage("Неполный файл будет удалён.")
                .setNegativeButton("Оставить", null)
                .setPositiveButton("Отменить загрузку", (dialog, button) -> cancelDownload(job))
                .show();
    }

    private void cancelDownload(DownloadJob job) {
        try {
            startService(new Intent(this, DownloadService.class).setAction(DownloadService.CANCEL)
                    .putExtra(DownloadService.DESTINATION, job.destination.toString()));
        } catch (IllegalStateException error) {
            toast("Не удалось отменить загрузку. Попробуйте ещё раз.");
        }
    }

    private void render() {
        DownloadJob job = DownloadJob.read(this);
        if (job == null) {
            name.setText("Нет текущей загрузки");
            details.setText(offlinePlayer == null ? "Торренты → Скачать на устройство" : "Торренты → Скачать в HomeCinema");
            progress.setVisibility(View.GONE);
            primary.setVisibility(View.GONE);
            open.setVisibility(View.GONE);
            cancel.setVisibility(View.GONE);
            errorText.setVisibility(View.GONE);
            return;
        }
        boolean done = DownloadJob.DONE.equals(job.state);
        boolean busy = DownloadService.busy;
        boolean cancelling = DownloadService.cancelling || DownloadJob.CANCELLING.equals(job.state);
        name.setText(job.file.name);
        String amount = Formatter.formatFileSize(this, job.written) + " / "
                + Formatter.formatFileSize(this, job.file.size);
        String status = cancelling ? "Отмена загрузки…" : done ? "Скачано" : busy ? "Загрузка" : "На паузе";
        details.setText(status + " · " + amount);
        errorText.setText(job.error);
        errorText.setVisibility(job.error.isEmpty() || cancelling ? View.GONE : View.VISIBLE);
        progress.setVisibility(done ? View.GONE : View.VISIBLE);
        progress.setProgress((int) Math.min(100, job.written * 100.0 / job.file.size));
        primary.setVisibility(done || cancelling ? View.GONE : View.VISIBLE);
        cancel.setVisibility(done || cancelling ? View.GONE : View.VISIBLE);
        cancel.setOnClickListener(v -> confirmCancel(job));
        primary.setText(busy ? "Пауза" : "Продолжить");
        primary.setOnClickListener(v -> {
            if (DownloadService.busy) startService(new Intent(this, DownloadService.class)
                    .setAction(DownloadService.PAUSE));
            else startDownload();
        });
        open.setVisibility(done ? View.VISIBLE : View.GONE);
        open.setOnClickListener(v -> {
            try {
                if (offlinePlayer != null) {
                    playOffline(job.destination, job.file.name);
                    return;
                }
                String mime = job.file.mimeType();
                startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(job.destination,
                        mime.startsWith("video/") ? mime : "video/*")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
            } catch (ActivityNotFoundException error) {
                toast("Открой сохранённый файл в VLC или другом плеере");
            }
        });
    }

    private void toast(String text) {
        Toast.makeText(this, text, Toast.LENGTH_LONG).show();
    }

}
