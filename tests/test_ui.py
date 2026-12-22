import copy
import ctypes
import json
import threading
import unittest
from ctypes import wintypes
from unittest.mock import Mock, patch

from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from jarvis.app import ROOT
from jarvis.ui import DecorativeWave, MainWindow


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
        self.register = patch("jarvis.ui.user32.RegisterHotKey", return_value=True).start()
        self.unregister = patch("jarvis.ui.user32.UnregisterHotKey", return_value=True).start()
        self.addCleanup(patch.stopall)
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

    def test_tray_exit_hides_windows_while_workers_stop(self):
        self.window.tray_available = True
        self.window.show()
        self.window.command_panel.show()
        self.window._set_running(True)
        worker = Mock()
        worker.is_alive.return_value = True
        self.window.assistant.worker = worker
        self.window.assistant.events.put(("phase", "command"))
        self.window.text_commands.events.put(("text_prompt", ""))
        with patch.object(self.window.application, "quit") as quit_app:
            exit_action = next(action for action in self.window.tray.contextMenu().actions()
                               if action.text() == "Exit")
            exit_action.trigger()
            self.assertFalse(self.window.isVisible())
            self.assertFalse(self.window.command_panel.isVisible())
            self.assertTrue(self.window.assistant.stop_event.is_set())
            self.window.show_window()
            self.window.poll()
            self.assertFalse(self.window.isVisible())
            self.assertFalse(self.window.command_panel.isVisible())
            self.assertEqual(self.window.overlays.phase, "idle")
            quit_app.assert_not_called()
            worker.is_alive.return_value = False
            self.window.poll()
            quit_app.assert_called_once()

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
            self.assertTrue(glow.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
            self.assertEqual(glow.geometry(), screen.geometry())
        first.rect = QRect(-1920, -100, 1600, 900)
        first.geometryChanged.emit(first.rect)
        self.assertEqual(overlays.windows[first].geometry(), first.rect)
        overlays.set_state("processing", True)
        self.assertTrue(overlays.windows[first].isVisible())
        overlays.set_state("confirmation", False)
        self.assertFalse(overlays.windows[first].isVisible())
        overlays.remove_screen(first)
        overlays.remove_screen(second)

    def test_overlay_renders_all_edges_with_transparent_center(self):
        screen = FakeScreen(QRect(0, 0, 640, 480))
        overlays = self.window.overlays
        overlays.add_screen(screen)
        try:
            overlays.set_state("command", True)
            image = overlays.windows[screen].grab().toImage()
            width, height = image.width(), image.height()
            for point in ((width // 2, 1), (width // 2, height - 2),
                          (1, height // 2), (width - 2, height // 2)):
                with self.subTest(point=point):
                    self.assertGreater(image.pixelColor(*point).alpha(), 0)
            self.assertEqual(image.pixelColor(width // 2, height // 2).alpha(), 0)
        finally:
            overlays.remove_screen(screen)

    def test_overlay_has_no_seams_where_edges_meet(self):
        screen = FakeScreen(QRect(0, 0, 640, 480))
        overlays = self.window.overlays
        overlays.add_screen(screen)
        try:
            overlays.set_state("command", True)
            pixmap = overlays.windows[screen].grab()
            image = pixmap.toImage()
            scale = pixmap.devicePixelRatio()
            x = round(2 * scale)
            for right in (False, True):
                for bottom in (False, True):
                    alphas = []
                    for y in (48, 49, 50, 51, 52):
                        px = image.width() - 1 - x if right else x
                        py = round(y * scale)
                        if bottom:
                            py = image.height() - 1 - py
                        alphas.append(image.pixelColor(px, py).alpha())
                    with self.subTest(right=right, bottom=bottom):
                        self.assertLessEqual(max(abs(a - b) for a, b in zip(alphas, alphas[1:])), 8)
        finally:
            overlays.remove_screen(screen)

    def test_glow_is_softer_narrower_and_breathes(self):
        screen = FakeScreen(QRect(0, 0, 640, 480))
        overlays = self.window.overlays
        overlays.add_screen(screen)
        try:
            overlays.set_state("command", True)
            self.assertTrue(overlays.timer.isActive())
            overlays.timer.stop()
            glow = overlays.windows[screen]
            pixmap = glow.grab()
            image = pixmap.toImage()
            scale = pixmap.devicePixelRatio()
            midpoint = image.width() // 2
            peak = image.pixelColor(midpoint, 0).alpha()
            self.assertGreaterEqual(peak, 70)
            self.assertLessEqual(peak, 74)
            self.assertEqual(image.pixelColor(midpoint, round(52 * scale)).alpha(), 0)
            for _ in range(25):
                overlays.animate()
            self.application.processEvents()
            faded = glow.grab().toImage().pixelColor(midpoint, 0).alpha()
            self.assertGreaterEqual(faded, peak * 0.45)
            self.assertLessEqual(faded, peak * 0.55)
            overlays.set_state("idle", False)
            self.assertFalse(overlays.timer.isActive())
            self.assertFalse(glow.isVisible())
        finally:
            overlays.remove_screen(screen)

    def test_corner_glow_does_not_stack_edge_opacity(self):
        screen = FakeScreen(QRect(0, 0, 640, 480))
        overlays = self.window.overlays
        overlays.add_screen(screen)
        try:
            overlays.set_state("command", True)
            overlays.timer.stop()
            image = overlays.windows[screen].grab().toImage()
            for x in (0, image.width() - 1):
                for y in (0, image.height() - 1):
                    with self.subTest(x=x, y=y):
                        edge = image.pixelColor(image.width() // 2, y).alpha()
                        self.assertLessEqual(abs(image.pixelColor(x, y).alpha() - edge), 4)
        finally:
            overlays.remove_screen(screen)

    def test_decorative_wave_animates_only_when_visible(self):
        self.window.show()
        self.application.processEvents()
        wave = self.window.findChild(DecorativeWave)
        self.assertTrue(wave.timer.isActive())
        first = wave.grab().toImage()
        QTest.qWait(250)
        self.assertNotEqual(first, wave.grab().toImage())
        self.window.settings_button.click()
        self.application.processEvents()
        self.assertFalse(wave.timer.isActive())
        self.window.pages.setCurrentIndex(0)
        self.application.processEvents()
        self.assertTrue(wave.timer.isActive())
        self.window.hide()
        self.application.processEvents()
        self.assertFalse(wave.timer.isActive())

    def test_dashboard_and_settings_navigation_keeps_status_visible(self):
        self.window.show()
        self.assertEqual(self.window.pages.currentIndex(), 0)
        self.window.settings_button.click()
        self.assertEqual(self.window.pages.currentIndex(), 1)
        self.assertTrue(self.window.status.isVisible())
        self.assertTrue(self.window.heard.isVisible())
        back = next(button for button in self.window.pages.currentWidget().findChildren(
            type(self.window.settings_button)) if button.text() == "Back to assistant")
        back.click()
        self.assertEqual(self.window.pages.currentIndex(), 0)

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
        self.assertEqual(self.window.activity_indicator.text(), "Listening active")
        self.window._set_running(False)
        self.assertEqual(self.window.activity_indicator.text(), "Microphone off")

    def test_existing_settings_default_to_british_male_voice(self):
        self.assertEqual(self.window.voice_combo.currentData(), "bm_george")
        self.assertGreaterEqual(self.window.voice_combo.findData("am_michael"), 0)
        self.assertGreaterEqual(self.window.voice_combo.findData("bf_emma"), 0)
        self.assertGreaterEqual(self.window.voice_combo.findData("af_heart"), 0)

    def test_last_heard_command_is_visible(self):
        self.window.assistant.events.put(("heard", "go to disney plus dot com"))
        self.window.poll()
        self.assertEqual(self.window.heard.text(), "Last heard: go to disney plus dot com")

    def test_eye_tracking_is_opt_in_and_stop_releases_it(self):
        self.assertIsNone(self.window.gaze.worker)
        with patch.object(self.window.gaze, "start", return_value=True) as start:
            self.window.toggle_gaze()
            start.assert_called_once()
            self.assertEqual(self.window.gaze_button.text(), "Stop eye tracking")
        self.window.gaze.worker = Mock()
        self.window.gaze.worker.is_alive.return_value = True
        self.window.toggle_gaze()
        self.assertTrue(self.window.gaze.stop_event.is_set())
        self.window.gaze.worker.is_alive.return_value = False

    def test_listening_shortcut_starts_or_requests_a_command(self):
        with patch.object(self.window, "start_listening") as start, \
             patch.object(self.window.assistant, "request_command", return_value=True) as request, \
             patch.object(self.window, "show_error") as error:
            self.window.shortcut_command()
            start.assert_called_once_with(shortcut=True)
            self.window._set_running(True)
            self.window.shortcut_command()
            request.assert_called_once()
            request.return_value = False
            self.window.shortcut_command()
            error.assert_called_once()
            error.reset_mock()
            self.window.stopping = True
            self.window.shortcut_command()
            error.assert_called_once()
            self.window._set_running(False)

    def test_continuous_hotkey_toggles_and_updates_glow_even_when_disabled(self):
        message = wintypes.MSG()
        message.message = 0x0312
        message.wParam = self.window.hotkey_filter.continuous_id
        with patch.object(self.window, "start_listening") as start:
            self.window.hotkey_filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message))
            start.assert_called_once_with(continuous=True)
        self.window._set_running(True)
        self.window.config["overlay_enabled"] = False
        self.window.toggle_continuous()
        self.assertTrue(self.window.assistant.continuous.is_set())
        self.assertEqual(self.window.overlays.phase, "continuous")
        self.assertTrue(all(window.isVisible() for window in self.window.overlays.windows.values()))
        self.assertTrue(self.window.overlays.timer.isActive())
        tick = self.window.overlays.tick
        QTest.qWait(170)
        self.assertNotEqual(self.window.overlays.tick, tick)
        self.window.assistant.events.put(("phase", "processing"))
        self.window.poll()
        self.assertEqual(self.window.overlays.phase, "continuous_processing")
        self.window.toggle_continuous()
        self.assertFalse(self.window.assistant.continuous.is_set())
        self.assertFalse(any(window.isVisible() for window in self.window.overlays.windows.values()))
        self.assertFalse(self.window.overlays.timer.isActive())
        self.window._set_running(False)

    def test_continuous_glow_colors_are_rendered(self):
        screen = next(iter(self.window.overlays.windows))
        glow = self.window.overlays.windows[screen]
        for phase, expected in (("continuous", (255, 200, 87)),
                                ("continuous_processing", (230, 230, 250))):
            with self.subTest(phase=phase):
                self.window.overlays.set_state(phase, True)
                image = glow.grab().toImage()
                color = image.pixelColor(image.width() - 3, image.height() - 3)
                for actual, wanted in zip((color.red(), color.green(), color.blue()), expected):
                    self.assertLessEqual(abs(actual - wanted), 2)

    def test_continuous_shortcut_changes_and_conflicts_are_rejected(self):
        self.window.continuous_shortcut.setKeySequence(QKeySequence("Alt+F8"))
        with patch("jarvis.ui.save_config") as save:
            self.assertTrue(self.window.save_settings())
        self.assertEqual(save.call_args.args[0]["continuous_shortcut"], "Alt+F8")
        self.register.assert_any_call(int(self.window.winId()), 0x4A56, 0x4001, 0x77)
        self.unregister.assert_any_call(int(self.window.winId()), 0x4A55)
        self.window.continuous_shortcut.setKeySequence(QKeySequence("Ctrl+I"))
        with patch("jarvis.ui.QMessageBox.warning"), patch("jarvis.ui.save_config") as save:
            self.assertFalse(self.window.save_settings())
            save.assert_not_called()

    def test_shortcut_field_captures_keystrokes_and_native_event_dispatches(self):
        self.window.listening_shortcut.setFocus()
        QTest.keyClick(self.window.listening_shortcut, Qt.Key.Key_F9, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(self.window.listening_shortcut.keySequence().toString(
            QKeySequence.SequenceFormat.PortableText), "Alt+F9")
        message = wintypes.MSG()
        message.message = 0x0312
        message.wParam = self.window.hotkey_filter.listening_id
        with patch.object(self.window, "start_listening") as start:
            handled = self.window.hotkey_filter.nativeEventFilter(
                b"windows_generic_MSG", ctypes.addressof(message))
        self.assertEqual(handled, (True, 0))
        start.assert_called_once_with(shortcut=True)

    def test_shortcut_opens_command_glow_and_processes_speech_without_wake(self):
        ready = threading.Event()
        finish = threading.Event()

        class FakeSpeech:
            def __init__(self, path, wake_phrase, stop, device=None, *, whisper_path):
                self.stop = stop

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def listen(self, *, wake=False, trigger=None, timeout=None, on_ready=None):
                if wake:
                    if not trigger.wait(2):
                        raise RuntimeError("Shortcut was not received.")
                    return None
                on_ready()
                ready.set()
                finish.wait(2)
                return "stop listening"

        message = wintypes.MSG()
        message.message = 0x0312
        message.wParam = self.window.hotkey_filter.listening_id
        try:
            with patch("jarvis.ui.save_config"), patch("jarvis.app.Voice"), \
                 patch("jarvis.app.LocalServer"), patch("jarvis.app.resolve_microphone"), \
                 patch("jarvis.app.Speech", FakeSpeech), patch.object(self.window.assistant, "record"):
                self.window.hotkey_filter.nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(message))
                self.assertTrue(ready.wait(2))
                self.window.poll()
                self.assertEqual(self.window.overlays.phase, "command")
                self.assertTrue(all(window.isVisible() for window in self.window.overlays.windows.values()))
                finish.set()
                self.window.assistant.worker.join(2)
                self.assertFalse(self.window.assistant.worker.is_alive())
                self.window.poll()
                self.assertEqual(self.window.heard.text(), "Last heard: stop listening")
                self.assertEqual(self.window.overlays.phase, "idle")
        finally:
            finish.set()

    def test_saving_shortcut_replaces_registration_only_after_success(self):
        self.window.listening_shortcut.setKeySequence(QKeySequence("Alt+F9"))
        with patch("jarvis.ui.save_config") as save:
            self.assertTrue(self.window.save_settings())
        self.assertEqual(save.call_args.args[0]["listening_shortcut"], "Alt+F9")
        self.register.assert_any_call(int(self.window.winId()), 0x4A54, 0x4001, 0x78)
        self.unregister.assert_any_call(int(self.window.winId()), 0x4A53)
        self.assertEqual(self.window.hotkey_filter.listening_id, 0x4A54)
        self.assertIn("Listening: Alt+F9", self.window.shortcut_hint.text())

    def test_shortcut_conflict_and_save_failure_keep_old_registration(self):
        self.window.listening_shortcut.setKeySequence(QKeySequence("Alt+F9"))
        self.register.return_value = False
        with patch("jarvis.ui.QMessageBox.warning"), patch("jarvis.ui.save_config") as save:
            self.assertFalse(self.window.save_settings())
            save.assert_not_called()
        self.assertEqual(self.window.hotkey_filter.listening_id, 0x4A53)
        self.assertIn("Listening: Ctrl+I", self.window.shortcut_hint.text())
        self.unregister.assert_not_called()
        self.register.return_value = True
        with patch("jarvis.ui.QMessageBox.warning"), \
             patch("jarvis.ui.save_config", side_effect=OSError("read-only")):
            self.assertFalse(self.window.save_settings())
        self.unregister.assert_called_once_with(int(self.window.winId()), 0x4A54)
        self.assertEqual(self.window.hotkey_filter.listening_id, 0x4A53)

    def test_missing_shortcut_registration_does_not_block_manual_listening(self):
        self.window.hotkey_filter.listening_id = None
        with patch("jarvis.ui.save_config"), patch.object(self.window.assistant, "start", return_value=True):
            self.window.start_listening()
        self.assertTrue(self.window.active)
        self.window._set_running(False)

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

    def test_text_dictation_restores_target_only_when_panel_has_focus(self):
        panel = int(self.window.command_panel.winId())
        with patch("jarvis.ui.user32.GetForegroundWindow", return_value=panel), \
             patch("jarvis.ui.user32.SetForegroundWindow") as restore:
            self.window.text_commands.events.put(("text_refocus", 123))
            self.window.poll_text()
        restore.assert_called_once_with(123)
        self.assertTrue(self.window.text_commands.refocus_event.is_set())
        self.window.text_commands.refocus_event.clear()
        with patch("jarvis.ui.user32.GetForegroundWindow", return_value=456), \
             patch("jarvis.ui.user32.SetForegroundWindow") as restore:
            self.window.text_commands.events.put(("text_refocus", 123))
            self.window.poll_text()
        restore.assert_not_called()
        self.assertTrue(self.window.text_commands.refocus_event.is_set())


if __name__ == "__main__":
    unittest.main()
