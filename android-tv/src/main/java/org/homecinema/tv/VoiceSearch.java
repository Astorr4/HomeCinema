package org.homecinema.tv;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;

import androidx.webkit.JavaScriptReplyProxy;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;

final class VoiceSearch implements RecognitionListener {
    private static final int SPEECH_ACTIVITY = 4;
    private static final int MICROPHONE_PERMISSION = 5;
    private static final String MICROPHONE = Manifest.permission.RECORD_AUDIO;
    private static final String NO_PROVIDER = "На приставке недоступно распознавание речи.";
    private static final String NO_SPEECH = "Речь не распознана. Попробуйте ещё раз.";
    private static final String NO_PERMISSION = "Разрешите HomeCinema доступ к микрофону для голосового поиска.";
    private static final String UNAVAILABLE = "Не удалось запустить голосовой поиск.";

    private final Activity activity;
    private JavaScriptReplyProxy reply;
    private Intent request;
    private SpeechRecognizer recognizer;
    private AlertDialog listening;

    VoiceSearch(Activity activity) {
        this.activity = activity;
    }

    void start(String language, JavaScriptReplyProxy target) {
        if (reply != null || activity.isFinishing() || !activity.hasWindowFocus()) {
            respond(target, "", "");
            return;
        }
        reply = target;
        request = createRequest(language);
        try {
            activity.startActivityForResult(request, SPEECH_ACTIVITY);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            if (!SpeechRecognizer.isRecognitionAvailable(activity)) {
                finish("", NO_PROVIDER);
            } else if (activity.checkSelfPermission(MICROPHONE) != PackageManager.PERMISSION_GRANTED) {
                activity.requestPermissions(new String[]{MICROPHONE}, MICROPHONE_PERMISSION);
            } else {
                listen();
            }
        }
    }

    static Intent createRequest(String language) {
        String tag = language != null && language.length() <= 16 && language.matches("[a-z]{2,3}(-[A-Z]{2})?")
                ? language : "ru-RU";
        return new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, tag)
                .putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
                .putExtra(RecognizerIntent.EXTRA_PROMPT, "Назовите фильм или сериал");
    }

    boolean onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode != SPEECH_ACTIVITY) return false;
        if (reply != null && resultCode == Activity.RESULT_OK && data != null) {
            result(data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS));
        } else if (resultCode == RecognizerIntent.RESULT_NO_MATCH) {
            finish("", NO_SPEECH);
        } else {
            finish("", resultCode == Activity.RESULT_CANCELED ? "" : UNAVAILABLE);
        }
        return true;
    }

    void onPermissionsResult(int requestCode, int[] grantResults) {
        if (requestCode != MICROPHONE_PERMISSION || reply == null) return;
        if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) listen();
        else finish("", NO_PERMISSION);
    }

    private void listen() {
        try {
            recognizer = SpeechRecognizer.createSpeechRecognizer(activity);
            recognizer.setRecognitionListener(this);
            listening = new AlertDialog.Builder(activity)
                    .setTitle("Голосовой поиск")
                    .setMessage("Назовите фильм или сериал")
                    .setNegativeButton("Отмена", (dialog, button) -> finish("", ""))
                    .setOnCancelListener(dialog -> finish("", ""))
                    .show();
            recognizer.startListening(request);
        } catch (IllegalStateException | SecurityException unavailable) {
            finish("", UNAVAILABLE);
        }
    }

    private void result(ArrayList<String> values) {
        String text = firstTranscript(values);
        finish(text, text.isEmpty() ? NO_SPEECH : "");
    }

    static String firstTranscript(ArrayList<String> values) {
        if (values == null) return "";
        for (String value : values) {
            if (value == null) continue;
            String text = value.replaceAll("[\\p{Cntrl}]+", " ").trim();
            if (!text.isEmpty()) return text.substring(0, text.offsetByCodePoints(0,
                    Math.min(160, text.codePointCount(0, text.length()))));
        }
        return "";
    }

    void pause() {
        if (recognizer != null) finish("", "");
    }

    void close() {
        reply = null;
        release();
    }

    private void finish(String transcript, String error) {
        JavaScriptReplyProxy target = reply;
        reply = null;
        release();
        if (target != null) respond(target, transcript, error);
    }

    private void release() {
        request = null;
        if (recognizer != null) {
            SpeechRecognizer active = recognizer;
            recognizer = null;
            active.destroy();
        }
        if (listening != null) {
            listening.dismiss();
            listening = null;
        }
    }

    private static void respond(JavaScriptReplyProxy target, String transcript, String error) {
        try {
            target.postMessage(new JSONObject().put("text", transcript).put("error", error).toString());
        } catch (JSONException | IllegalStateException ignored) {
            // The WebView document can close while Android is recognizing speech.
        }
    }

    @Override public void onResults(Bundle results) {
        if (recognizer != null) result(results == null ? null : results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION));
    }

    @Override public void onError(int error) {
        if (recognizer == null) return;
        switch (error) {
            case SpeechRecognizer.ERROR_SPEECH_TIMEOUT:
            case SpeechRecognizer.ERROR_NO_MATCH:
                finish("", NO_SPEECH);
                break;
            case SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS:
                finish("", NO_PERMISSION);
                break;
            case SpeechRecognizer.ERROR_NETWORK:
            case SpeechRecognizer.ERROR_NETWORK_TIMEOUT:
                finish("", "Распознавание речи недоступно. Проверьте подключение к интернету.");
                break;
            default:
                finish("", UNAVAILABLE);
        }
    }

    @Override public void onReadyForSpeech(Bundle params) {}
    @Override public void onBeginningOfSpeech() {}
    @Override public void onRmsChanged(float rmsdB) {}
    @Override public void onBufferReceived(byte[] buffer) {}
    @Override public void onEndOfSpeech() {}
    @Override public void onPartialResults(Bundle partialResults) {}
    @Override public void onEvent(int eventType, Bundle params) {}
}
