import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jarvis.visual import (VisualWindow, VisualMatch, _check, capture_visual, find_visual_matches,
                           invoke_visual_match, mouse_click)


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.page = VisualWindow(10, 20, (100, 100, 500, 500), "C:\\example.exe")
        self.stop = threading.Event()

    @patch("jarvis.visual.user32.IsIconic", return_value=False)
    @patch("jarvis.visual._bounds", return_value=(100, 100, 500, 500))
    @patch("jarvis.visual.psutil.Process")
    @patch("jarvis.visual.auto.ControlFromHandle", return_value=SimpleNamespace(ProcessId=20))
    @patch("jarvis.visual.user32.GetForegroundWindow", return_value=10)
    def test_captures_arbitrary_application(self, foreground, control, process, bounds, iconic):
        process.return_value.exe.return_value = "C:\\example.exe"
        self.assertEqual(capture_visual(), self.page)

    @patch("jarvis.visual._recognize")
    @patch("jarvis.visual._check", return_value=True)
    def test_exact_words_can_span_a_line_and_are_ordered(self, check, recognize):
        recognize.return_value = [[
            {"text": "My", "x": 20, "y": 10, "width": 10, "height": 10},
            {"text": "Library", "x": 35, "y": 10, "width": 40, "height": 10},
            {"text": "Library", "x": 100, "y": 10, "width": 40, "height": 10},
        ]]
        self.assertEqual(find_visual_matches(self.page, "my library", self.stop),
                         [VisualMatch("My Library", (20, 10, 75, 20))])
        self.assertEqual(len(find_visual_matches(self.page, "library", self.stop)), 2)

    @patch("jarvis.visual.user32.SendInput")
    @patch("jarvis.visual.find_visual_matches", return_value=[])
    @patch("jarvis.visual._check", return_value=True)
    def test_changed_text_is_not_clicked(self, check, find, send):
        with self.assertRaisesRegex(RuntimeError, "changed or moved"):
            invoke_visual_match(self.page, VisualMatch("Library", (1, 2, 3, 4)), self.stop)
        send.assert_not_called()

    @patch("jarvis.visual.user32.SendInput")
    @patch("jarvis.visual.find_visual_matches")
    @patch("jarvis.visual._check", return_value=True)
    def test_cancel_during_recognition_does_not_click(self, check, find, send):
        def cancel(*args):
            self.stop.set()
            return []
        find.side_effect = cancel
        self.assertFalse(invoke_visual_match(self.page, VisualMatch("Library", (1, 2, 3, 4)), self.stop))
        send.assert_not_called()

    @patch("jarvis.visual.user32.GetForegroundWindow", return_value=99)
    def test_changed_foreground_is_rejected(self, foreground):
        with self.assertRaisesRegex(RuntimeError, "active window changed"):
            _check(self.page, self.stop)

    @patch("jarvis.visual.user32.SendInput")
    @patch("jarvis.visual.user32.GetAncestor", return_value=99)
    @patch("jarvis.visual.user32.WindowFromPoint", return_value=11)
    @patch("jarvis.visual.find_visual_matches")
    @patch("jarvis.visual._check", return_value=True)
    def test_obscured_target_is_not_clicked(self, check, find, point, ancestor, send):
        selected = VisualMatch("Library", (1, 2, 30, 20))
        find.return_value = [selected]
        with self.assertRaisesRegex(RuntimeError, "obscured"):
            invoke_visual_match(self.page, selected, self.stop)
        send.assert_not_called()

    @patch("jarvis.visual.user32.SendInput", return_value=3)
    @patch("jarvis.visual.user32.GetSystemMetrics", side_effect=[0, 0, 1920, 1080])
    @patch("jarvis.visual.user32.GetAncestor", return_value=10)
    @patch("jarvis.visual.user32.WindowFromPoint", return_value=11)
    @patch("jarvis.visual.user32.GetForegroundWindow", return_value=10)
    @patch("jarvis.visual.find_visual_matches")
    @patch("jarvis.visual._check", return_value=True)
    def test_unchanged_unobscured_target_sends_click(self, check, find, foreground, point, ancestor, metrics, send):
        selected = VisualMatch("Library", (1, 2, 30, 20))
        find.return_value = [selected]
        self.assertTrue(invoke_visual_match(self.page, selected, self.stop))
        self.assertEqual(send.call_args.args[0], 3)

    @patch("jarvis.visual.user32.SendInput", return_value=3)
    @patch("jarvis.visual.user32.GetSystemMetrics", side_effect=[0, 0, 1920, 1080])
    @patch("jarvis.visual.user32.GetAncestor", return_value=10)
    @patch("jarvis.visual.user32.WindowFromPoint", return_value=11)
    @patch("jarvis.visual.user32.GetForegroundWindow", return_value=10)
    @patch("jarvis.visual.find_visual_matches")
    @patch("jarvis.visual._check", return_value=True)
    def test_right_click_sends_right_button_events(self, check, find, foreground, point, ancestor, metrics, send):
        selected = VisualMatch("Library", (1, 2, 30, 20))
        find.return_value = [selected]
        self.assertTrue(invoke_visual_match(self.page, selected, self.stop, button="right"))
        inputs = send.call_args.args[1]
        self.assertEqual(inputs[1].mi.dwFlags & 0x78, 0x08)
        self.assertEqual(inputs[2].mi.dwFlags & 0x78, 0x10)

    @patch("jarvis.visual.user32.SendInput", side_effect=[2, 1])
    @patch("jarvis.visual.user32.GetSystemMetrics", side_effect=[0, 0, 1920, 1080])
    @patch("jarvis.visual.user32.GetAncestor", return_value=10)
    @patch("jarvis.visual.user32.WindowFromPoint", return_value=11)
    @patch("jarvis.visual.user32.GetForegroundWindow", return_value=10)
    def test_partial_right_click_releases_button(self, foreground, point, ancestor, metrics, send):
        with self.assertRaisesRegex(RuntimeError, "complete mouse click"):
            mouse_click(10, 200, 200, "right")
        self.assertEqual(send.call_count, 2)
        self.assertEqual(send.call_args.args[1][0].mi.dwFlags & 0x78, 0x10)


if __name__ == "__main__":
    unittest.main()
