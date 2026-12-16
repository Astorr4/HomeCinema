"""Connect Lampa's voice-search controls to HomeCinema's Android bridge."""

import argparse
from pathlib import Path
import re


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f"Expected one voice-search integration point: {old[:90]}")
        source = source.replace(old, new, 1)

    source, changes = re.subn(
        r"  function voiceStart\(\) \{\n[^\n]+AndroidJS\.voiceStart\(\);[^\n]+\n  \}",
        '''  function voiceStart(callback, language) {
    if (window.homecinemaNative) {
      if (!window.homecinemaNative.voiceSearch) {
        return Noty.show('Обновите HomeCinema до версии 1.3 для голосового поиска.');
      }
      window.homecinemaNative.voiceSearch(language || 'ru-RU', function (result) {
        if (result.error) Noty.show(result.error);
        else if (result.text && typeof callback === 'function') callback(result.text);
      });
    } else if (window.AndroidJS && typeof window.AndroidJS.voiceStart === 'function' && checkVersion(25)) {
      if (typeof callback === 'function') window.voiceResult = callback;
      AndroidJS.voiceStart();
    } else {
      Lampa.Noty.show("Работает только на Android TV");
    }
  }''',
        source,
    )
    if changes != 1:
        raise ValueError("Expected one Android voice-search entry point")
    replace(
        "    var recognition;\n    var simple =",
        '''    var recognition;
    var keyboardClosed = false;
    function startAndroidVoice(keyboard) {
      if (params.nomic) return;
      Android.voiceStart(function (text) {
        if (!keyboardClosed) keyboard.value(text);
      }, _lang_codes[Storage.get('language', 'ru')] || 'en-US');
    }
    var simple =''',
    )
    replace(
        "(window.SpeechRecognition || window.webkitSpeechRecognition) && !params.nomic",
        "(window.homecinemaNative || window.SpeechRecognition || window.webkitSpeechRecognition) && !params.nomic",
    )
    source, changes = re.subn(
        r"if \(Platform\.is\('android'\)\) \{\n( +)Android\.voiceStart\(\);\n +window\.voiceResult = _this\.value\.bind\(_this\);",
        r"if (window.homecinemaNative || Platform.is('android')) {\n\1startAndroidVoice(_this);",
        source,
    )
    if changes != 2:
        raise ValueError("Expected both keyboard microphone handlers")
    replace(
        "      var SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;",
        "      if (window.homecinemaNative) return;\n\n"
        "      var SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;",
    )
    replace(
        "    this.destroy = function () {\n      try {\n        if (simple) {",
        "    this.destroy = function () {\n      keyboardClosed = true;\n      try {\n        if (simple) {",
    )
    return source


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("original", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    args.output.write_text(patch(args.original.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
