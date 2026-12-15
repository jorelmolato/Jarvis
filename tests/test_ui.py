import copy
import json
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtWidgets import QApplication

from jarvis.app import ROOT
from jarvis.ui import MainWindow


class FakeScreen(QObject):
    geometryChanged = Signal(QRect)

    def __init__(self, geometry):
        super().__init__()
        self.rect = geometry

    def geometry(self):
        return self.rect


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setQuitOnLastWindowClosed(False)

    def setUp(self):
        with (ROOT / "config.example.json").open(encoding="utf-8") as file:
            config = json.load(file)
        path = ROOT / config["speech_model"]
        self.window = MainWindow(self.application, copy.deepcopy(config), path)

    def tearDown(self):
        self.window.exit_app()
        self.window.poll()
        self.window.deleteLater()
        self.application.processEvents()

    def test_close_hides_without_stopping_and_tray_restores(self):
        self.window.tray_available = True
        self.window.show()
        with patch.object(self.window.assistant, "stop") as stop:
            self.window.close()
            self.assertFalse(self.window.isVisible())
            stop.assert_not_called()
        self.window.show_window()
        self.assertTrue(self.window.isVisible())

    def test_overlay_tracks_multiple_screens_and_respects_disabled_setting(self):
        overlays = self.window.overlays
        first = FakeScreen(QRect(0, 0, 1920, 1080))
        second = FakeScreen(QRect(-1280, 0, 1280, 1024))
        overlays.add_screen(first)
        overlays.add_screen(second)
        overlays.set_state("command", True)
        for screen in (first, second):
            glow = overlays.windows[screen]
            self.assertTrue(glow.isVisible())
            self.assertTrue(glow.windowFlags() & Qt.WindowType.WindowTransparentForInput)
            self.assertEqual(glow.geometry().right(), screen.geometry().right())
            self.assertEqual(glow.geometry().bottom(), screen.geometry().bottom())
        overlays.set_state("processing", True)
        self.assertTrue(overlays.windows[first].isVisible())
        overlays.set_state("confirmation", False)
        self.assertFalse(overlays.windows[first].isVisible())
        overlays.remove_screen(first)
        overlays.remove_screen(second)

    def test_settings_are_saved_and_disabled_while_listening(self):
        self.window.wake.setText("hello jarvis")
        self.window.volume.setValue(42)
        self.window.voice_combo.setCurrentIndex(self.window.voice_combo.findData("af_heart"))
        self.window.overlay_check.setChecked(False)
        with patch("jarvis.ui.save_config") as save:
            self.assertTrue(self.window.save_settings())
        self.assertEqual(save.call_args.args[0]["wake_phrase"], "hello jarvis")
        self.assertEqual(save.call_args.args[0]["voice_volume"], 42)
        self.assertEqual(save.call_args.args[0]["voice"], "af_heart")
        self.assertFalse(save.call_args.args[0]["overlay_enabled"])
        self.window._set_running(True)
        self.assertFalse(self.window.tabs.isEnabled())
        self.assertTrue(self.window.stop_button.isEnabled())
        self.window._set_running(False)

    def test_existing_settings_default_to_british_male_voice(self):
        self.assertEqual(self.window.voice_combo.currentData(), "bm_george")
        self.assertGreaterEqual(self.window.voice_combo.findData("am_michael"), 0)
        self.assertGreaterEqual(self.window.voice_combo.findData("bf_emma"), 0)
        self.assertGreaterEqual(self.window.voice_combo.findData("af_heart"), 0)

    def test_last_heard_command_is_visible(self):
        self.window.assistant.events.put(("heard", "go to disney plus dot com"))
        self.window.poll()
        self.assertEqual(self.window.heard.text(), "Last heard: go to disney plus dot com")

    def test_text_confirmation_shows_buttons_and_preserves_question(self):
        events = self.window.text_commands.events
        events.put(("phase", "confirmation"))
        events.put(("text_response", "I heard example.com. Open this website? Say confirm or cancel."))
        events.put(("text_status", "Confirm website: example.com"))
        events.put(("text_prompt", ""))
        self.window.poll_text()
        self.assertTrue(self.window.text_prompt)
        self.assertFalse(self.window.command_panel.confirm.isHidden())
        self.assertIn("example.com", self.window.command_panel.message.text())
        self.assertFalse(self.window.command_panel.input.isEnabled())
        self.window.cancel_text()

    def test_refocus_waits_for_shortcut_keys_to_be_released(self):
        self.window.text_refocus = True
        with patch("jarvis.ui.user32.GetAsyncKeyState", return_value=-32768), \
             patch("jarvis.ui.QTimer.singleShot") as schedule:
            self.window.finish_refocus()
        self.assertFalse(self.window.text_commands.refocus_event.is_set())
        schedule.assert_called_once()
        with patch("jarvis.ui.user32.GetAsyncKeyState", return_value=0):
            self.window.finish_refocus()
        self.assertTrue(self.window.text_commands.refocus_event.is_set())


if __name__ == "__main__":
    unittest.main()
