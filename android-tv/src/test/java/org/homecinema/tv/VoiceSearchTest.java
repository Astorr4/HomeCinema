package org.homecinema.tv;

import static org.junit.Assert.assertEquals;

import android.content.Intent;
import android.speech.RecognizerIntent;

import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;

import java.util.ArrayList;
import java.util.List;

@RunWith(RobolectricTestRunner.class)
@Config(sdk = 35)
public final class VoiceSearchTest {
    @Test
    public void requestsFreeFormSpeechInTheInterfaceLanguage() {
        Intent request = VoiceSearch.createRequest("en-US");
        assertEquals(RecognizerIntent.ACTION_RECOGNIZE_SPEECH, request.getAction());
        assertEquals(RecognizerIntent.LANGUAGE_MODEL_FREE_FORM,
                request.getStringExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL));
        assertEquals("en-US", request.getStringExtra(RecognizerIntent.EXTRA_LANGUAGE));
        assertEquals("ru-RU", VoiceSearch.createRequest("https://example.invalid")
                .getStringExtra(RecognizerIntent.EXTRA_LANGUAGE));
    }

    @Test
    public void usesFirstNonEmptyResultWithTheCatalogueLengthLimit() {
        assertEquals("", VoiceSearch.firstTranscript(null));
        assertEquals("Работай позже пей сейчас", VoiceSearch.firstTranscript(
                new ArrayList<>(List.of("  ", " Работай позже\nпей сейчас ", "другое название"))));
        assertEquals("🎬".repeat(160), VoiceSearch.firstTranscript(
                new ArrayList<>(List.of("🎬".repeat(161)))));
    }
}
