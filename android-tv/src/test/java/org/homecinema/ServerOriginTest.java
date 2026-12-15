package org.homecinema;

import android.net.Uri;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class ServerOriginTest {
    @Test
    public void normalizesHttpsAndRejectsAnAddressWithCredentialsOrPath() {
        assertEquals("https://cinema.example.test", ServerOrigin.parse(" HTTPS://CINEMA.EXAMPLE.TEST:443/ "));
        for (String invalid : new String[] {
                "http://cinema.example.test", "https://cinema.example.test:8443",
                "https://user@cinema.example.test", "https://cinema.example.test/path",
                "https://cinema.example.test?query", "https://cinema.example.test/#fragment"
        }) {
            assertNull(invalid, ServerOrigin.parse(invalid));
        }
    }

    @Test
    public void matchesOnlyTheChosenServer() {
        String origin = "https://cinema.example.test";
        assertTrue(ServerOrigin.matches(origin, Uri.parse(origin + ":443/torrserver/stream")));
        assertFalse(ServerOrigin.matches(origin, Uri.parse(origin + ":8443/torrserver/stream")));
        assertFalse(ServerOrigin.matches(origin, Uri.parse(origin + "@elsewhere.test/")));
        assertFalse(ServerOrigin.matches(origin, Uri.parse(origin + ".elsewhere.test/")));
    }
}
