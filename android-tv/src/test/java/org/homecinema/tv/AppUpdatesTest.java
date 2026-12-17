package org.homecinema.tv;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;

import android.content.pm.Signature;

import org.json.JSONException;
import org.json.JSONObject;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class AppUpdatesTest {
    private JSONObject metadata() throws JSONException {
        return new JSONObject().put("versionCode", 4).put("versionName", "1.3")
                .put("size", 3_900_000).put("sha256", "E4".repeat(32))
                .put("url", "https://example.invalid/extra.apk");
    }

    @Test
    public void releaseMetadataCannotChangeHostOrPath() throws JSONException {
        AppUpdates.Offer offer = AppUpdates.Offer.parse(metadata());
        assertEquals(4, offer.versionCode);
        assertEquals("1.3", offer.versionName);
        assertEquals("e4".repeat(32), offer.sha256);
        assertEquals("/homecinema-updates/4.apk", offer.path(AppUpdates.PUBLIC_UPDATES));
        assertEquals("/homecinema-server-updates/4.apk", offer.path("/homecinema-server-updates/"));
    }

    @Test
    public void rejectsInvalidMetadataAndOversizedTransfers() throws Exception {
        assertThrows(JSONException.class, () -> AppUpdates.Offer.parse(metadata().put("versionCode", "4")));
        assertThrows(JSONException.class, () -> AppUpdates.Offer.parse(metadata().put("versionName", "\nInstall now")));
        assertThrows(JSONException.class, () -> AppUpdates.Offer.parse(metadata().put("sha256", "00")));
        assertThrows(JSONException.class, () -> AppUpdates.Offer.parse(metadata().put("size", 150_000_000)));
        ByteArrayOutputStream result = new ByteArrayOutputStream();
        assertThrows(IOException.class, () -> AppUpdates.copy(new ByteArrayInputStream(new byte[5]), result, 4, null));
        assertEquals(0, result.size());
        assertEquals(4, AppUpdates.copy(new ByteArrayInputStream(new byte[4]), result, 4, null));
    }

    @Test
    public void reportsWrittenBytesAndReachesOneHundredOnlyForACompleteTransfer() throws Exception {
        int size = 128 * 1024;
        List<Integer> percentages = new ArrayList<>();
        ByteArrayOutputStream result = new ByteArrayOutputStream();
        assertEquals(size, AppUpdates.copy(new ByteArrayInputStream(new byte[size]), result, size, percent -> {
            assertEquals(size * percent / 100, result.size());
            percentages.add(percent);
        }));
        assertEquals(List.of(25, 50, 75, 100), percentages);

        result.reset();
        percentages.clear();
        assertEquals(size / 2, AppUpdates.copy(new ByteArrayInputStream(new byte[size / 2]),
                result, size, percentages::add));
        assertEquals(List.of(25, 50), percentages);

        result.reset();
        percentages.clear();
        assertThrows(IOException.class, () -> AppUpdates.copy(new ByteArrayInputStream(new byte[size + 1]),
                result, size, percentages::add));
        assertEquals(List.of(25, 50, 75), percentages);
    }

    @Test
    public void onlyAcceptsSameNonEmptySignerSet() {
        Signature release = new Signature("aa");
        Signature other = new Signature("bb");
        assertTrue(AppUpdates.sameSigners(new Signature[]{release}, new Signature[]{new Signature("aa")}));
        assertFalse(AppUpdates.sameSigners(new Signature[]{release}, new Signature[]{other}));
        assertFalse(AppUpdates.sameSigners(new Signature[]{release}, new Signature[]{release, other}));
        assertFalse(AppUpdates.sameSigners(new Signature[0], new Signature[0]));
    }
}
