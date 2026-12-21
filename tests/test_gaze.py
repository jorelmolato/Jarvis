import threading
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from jarvis.gaze import GazeTracker
from jarvis.gaze_target import AccessibleTarget, find_gaze_target, invoke_gaze_target
from jarvis.visual import VisualMatch, VisualWindow, find_gaze_match


class GazeTests(unittest.TestCase):
    def setUp(self):
        self.tracker = GazeTracker()
        self.page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        self.stop = threading.Event()

    def test_snapshot_requires_recent_stable_samples(self):
        now = time.monotonic()
        self.tracker.samples.extend((now - 0.1, x, 100) for x in (100, 101, 99, 100))
        self.assertEqual(self.tracker.snapshot(), ((100, 100), 0))
        self.tracker.samples.append((now, 400, 100))
        with self.assertRaisesRegex(RuntimeError, "unstable"):
            self.tracker.snapshot()
        self.tracker.stop()
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.tracker.snapshot()

    @patch("jarvis.gaze_target.auto.ControlFromPoint")
    def test_tab_uses_selection_pattern(self, control_from_point):
        from jarvis.gaze_target import _accessible
        from jarvis.gaze_target import auto
        control = SimpleNamespace(ControlTypeName="TabItemControl", IsEnabled=True, IsOffscreen=False,
                                  Name="Library", BoundingRectangle=SimpleNamespace(left=80, top=80,
                                                                                    right=130, bottom=120),
                                  GetRuntimeId=lambda: (1,),
                                  GetPattern=lambda pattern: object() if pattern == auto.PatternId.SelectionItemPattern
                                  else None)
        control_from_point.return_value = control
        self.assertEqual(_accessible((100, 100)).pattern, "select")

    @patch("jarvis.gaze_target.find_gaze_match")
    @patch("jarvis.gaze_target._accessible")
    @patch("jarvis.gaze_target._unobscured")
    @patch("jarvis.gaze_target._check", return_value=True)
    def test_accessibility_takes_priority_over_text(self, check, unobscured, accessible, ocr):
        target = AccessibleTarget((100, 100), (1,), "Library", "ButtonControl", (80, 80, 130, 120), "invoke")
        accessible.return_value = target
        self.assertEqual(find_gaze_target(self.page, (100, 100), self.stop), target)
        ocr.assert_not_called()
        accessible.return_value = None
        fallback = VisualMatch("Library", (80, 80, 130, 120))
        ocr.return_value = fallback
        self.assertEqual(find_gaze_target(self.page, (100, 100), self.stop), fallback)

    @patch("jarvis.visual._recognize")
    @patch("jarvis.visual._check", return_value=True)
    def test_visual_fallback_rejects_ambiguous_nearby_text(self, check, recognize):
        recognize.return_value = [[
            {"text": "One", "x": 90, "y": 90, "width": 20, "height": 20},
            {"text": "Two", "x": 120, "y": 90, "width": 20, "height": 20},
        ]]
        with self.assertRaisesRegex(RuntimeError, "one text target"):
            find_gaze_match(self.page, (100, 100), self.stop)

    @patch("jarvis.gaze_target._accessible", return_value=None)
    @patch("jarvis.gaze_target._unobscured")
    @patch("jarvis.gaze_target._check", return_value=True)
    def test_changed_accessible_control_is_not_invoked(self, check, unobscured, accessible):
        target = AccessibleTarget((100, 100), (1,), "Library", "ButtonControl", (80, 80, 130, 120), "invoke")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            invoke_gaze_target(self.page, target, self.stop)


if __name__ == "__main__":
    unittest.main()
