package org.homecinema.download;

import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.Application;
import android.content.Intent;
import android.net.Uri;
import android.os.Looper;

import org.homecinema.ServerOrigin;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;

import java.io.File;
import java.nio.file.Files;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class DownloadCancellationTest {
    @Test
    public void cancellingPausedDownloadRemovesOnlyItsPartialFile() throws Exception {
        Application app = RuntimeEnvironment.getApplication();
        ServerOrigin.save(app, "https://cinema.example.test");
        File directory = DownloadJob.offlineDirectory(app);
        assertTrue(directory.isDirectory() || directory.mkdirs());
        File completed = File.createTempFile("finished", ".mkv", directory);
        File partial = File.createTempFile("partial", ".mkv", directory);
        Files.write(partial.toPath(), new byte[] {1, 2, 3});
        saveJob(app, completed);
        DownloadJob.complete(app, DownloadJob.read(app));
        saveJob(app, partial);
        DownloadJob.update(app, DownloadJob.PAUSED, 3, "");

        DownloadService service = Robolectric.buildService(DownloadService.class).create().get();
        service.onStartCommand(new Intent().setAction(DownloadService.CANCEL)
                .putExtra(DownloadService.DESTINATION, Uri.fromFile(completed).toString()), 0, 1);
        assertTrue(partial.isFile());
        assertFalse(DownloadService.busy);
        service.onStartCommand(new Intent().setAction(DownloadService.CANCEL)
                .putExtra(DownloadService.DESTINATION, Uri.fromFile(partial).toString()), 0, 2);

        long deadline = System.nanoTime() + 3_000_000_000L;
        while (DownloadService.busy && System.nanoTime() < deadline) {
            Thread.sleep(25);
            shadowOf(Looper.getMainLooper()).idle();
        }
        assertFalse(DownloadService.busy);
        assertNull(DownloadJob.read(app));
        assertFalse(partial.exists());
        assertTrue(completed.isFile());
        assertTrue(DownloadJob.hasCompleted(app, Uri.fromFile(completed)));
    }

    private static void saveJob(Application app, File file) {
        Uri link = Uri.parse("homecinema-download://file?hash=0123456789abcdef0123456789abcdef01234567"
                + "&index=1&size=1000&name=Test.mkv");
        assertTrue(DownloadJob.create(app, DownloadJob.FileSpec.parse(link), Uri.fromFile(file)));
    }
}
