import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis.app import load_config, save_config, validate_config
from jarvis.audio import resolve_microphone
from jarvis.hotkeys import parse_listening_shortcut


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)
        self.config = {
            "wake_phrase": "hey jarvis", "speech_model": str(self.root),
            "ollama_model": "local", "apps": {"chrome": "C:\\chrome.exe"},
            "dictation_fields": [],
        }

    def test_round_trip_and_existing_config_compatibility(self):
        path = self.root / "settings.json"
        self.config.update({"microphone": {"name": "Mic", "hostapi": "WASAPI"},
                            "voice_volume": 35, "overlay_enabled": False})
        save_config(self.config, path)
        loaded, speech_path = load_config(path)
        self.assertEqual(loaded, self.config)
        self.assertEqual(speech_path, self.root)
        old = copy.deepcopy(self.config)
        del old["microphone"], old["voice_volume"], old["overlay_enabled"]
        old["wake_phrase"] = "Hey Jarvis"
        validate_config(old)

    def test_invalid_settings_do_not_replace_saved_config(self):
        path = self.root / "settings.json"
        save_config(self.config, path)
        invalid = dict(self.config, voice_volume=101)
        with self.assertRaises(ValueError):
            save_config(invalid, path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), self.config)
        for voice in ("unknown", None, []):
            with self.subTest(voice=voice), self.assertRaises(ValueError):
                validate_config(dict(self.config, voice=voice))

    def test_listening_shortcuts_are_validated(self):
        self.assertEqual(parse_listening_shortcut("Ctrl+I"), (0x4002, 0x49))
        self.assertEqual(parse_listening_shortcut("Alt+Shift+F12"), (0x4005, 0x7B))
        for shortcut in ("", "I", "Ctrl+Alt+Space", "Ctrl+I, Ctrl+J", "Meta+I", "Ctrl+Left", None):
            with self.subTest(shortcut=shortcut), self.assertRaises(ValueError):
                validate_config(dict(self.config, listening_shortcut=shortcut))
        with self.assertRaisesRegex(ValueError, "must be different"):
            validate_config(dict(self.config, continuous_shortcut="Ctrl+I"))
        with self.assertRaises(ValueError):
            validate_config(dict(self.config, continuous_shortcut="Ctrl+Alt+Space"))

    @patch("jarvis.audio.sd.check_input_settings")
    @patch("jarvis.audio.microphones")
    def test_unavailable_or_ambiguous_microphone_does_not_fall_back(self, microphones, check):
        selection = {"name": "Mic", "hostapi": "WASAPI"}
        for devices in ([], [(1, selection), (2, selection)]):
            microphones.return_value = devices
            with self.assertRaisesRegex(RuntimeError, "unavailable or ambiguous"):
                resolve_microphone(selection)
            check.assert_not_called()
        microphones.return_value = [(3, selection)]
        self.assertEqual(resolve_microphone(selection), 3)
        check.assert_called_once_with(device=3, channels=1, dtype="int16", samplerate=16000)


if __name__ == "__main__":
    unittest.main()
