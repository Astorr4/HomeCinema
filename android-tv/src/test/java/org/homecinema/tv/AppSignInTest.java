package org.homecinema.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;
import static org.robolectric.Shadows.shadowOf;

import android.app.Activity;
import android.os.Looper;
import android.webkit.CookieManager;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import java.util.concurrent.atomic.AtomicBoolean;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class AppSignInTest {
    @Test
    public void restoresRememberedDeviceAfterWebViewLosesCookieAndClearsItOnSignOut() {
        String origin = "https://cinema.example.test";
        String deviceCookie = "__Host-HomeCinema=app." + "a".repeat(43);
        CookieManager cookies = CookieManager.getInstance();
        cookies.removeAllCookies(null);
        try (var controller = Robolectric.buildActivity(Activity.class).create()) {
            Activity activity = controller.get();
            cookies.setCookie(origin, deviceCookie + "; Path=/; Secure; HttpOnly");
            new AppSignIn(activity, origin).signInUpdated();

            cookies.removeAllCookies(null);
            assertNull(cookies.getCookie(origin));
            AtomicBoolean opened = new AtomicBoolean();
            new AppSignIn(activity, origin).restore(() -> opened.set(true));
            shadowOf(Looper.getMainLooper()).idle();
            assertTrue(opened.get());
            assertEquals(deviceCookie, cookies.getCookie(origin));

            cookies.removeAllCookies(null);
            new AppSignIn(activity, origin).signInUpdated();
            opened.set(false);
            new AppSignIn(activity, origin).restore(() -> opened.set(true));
            assertTrue(opened.get());
            assertNull(cookies.getCookie(origin));
        } finally {
            cookies.removeAllCookies(null);
        }
    }
}
