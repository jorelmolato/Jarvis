import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import eyetrax_worker
from jarvis.gaze import GazeTracker
from jarvis.gaze_target import AccessibleTarget, find_gaze_target, invoke_gaze_target
from jarvis.visual import VisualMatch, VisualWindow, find_gaze_matches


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

    def test_tracker_process_reports_points_and_stops(self):
        script = ("import json,time; "
                  "print(json.dumps({'kind':'point','value':[100,200]}), flush=True); "
                  "time.sleep(30)")
        worker = threading.Thread(target=self.tracker._run,
                                  args=([sys.executable, "-u", "-c", script], 500, 500))
        worker.start()
        try:
            self.assertEqual(self.tracker.events.get(timeout=10), ("point", (0.2, 0.4)))
        finally:
            self.tracker.stop()
            worker.join(timeout=10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.tracker.events.get(timeout=2), ("done", ""))
        self.assertIsNone(self.tracker.process)

    def test_unexpected_process_exit_reports_diagnostics(self):
        script = "import sys; print('tracker failed', file=sys.stderr); sys.exit(7)"
        self.tracker._run([sys.executable, "-c", script], 500, 500)
        kind, message = self.tracker.events.get_nowait()
        self.assertEqual(kind, "error")
        self.assertIn("exit 7", message)
        self.assertIn("tracker failed", message)
        self.assertEqual(self.tracker.events.get_nowait(), ("done", ""))

    def test_marker_smooths_jitter_but_resets_after_tracking_is_lost(self):
        script = ("import json; "
                  "[print(json.dumps({'kind': k, 'value': v}), flush=True) for k,v in "
                  "[('point',[100,100]),('point',[110,100]),('lost','lost'),('point',[200,100])]]")
        self.tracker._run([sys.executable, "-u", "-c", script], 500, 500)
        self.assertEqual(self.tracker.events.get_nowait(), ("point", (0.2, 0.2)))
        self.assertEqual(self.tracker.events.get_nowait(), ("point", (0.204, 0.2)))
        self.assertEqual(self.tracker.events.get_nowait(), ("lost", "lost"))
        self.assertEqual(self.tracker.events.get_nowait(), ("point", (0.4, 0.2)))

    @unittest.skipUnless(sys.platform == "win32", "Windows process handles are required")
    def test_tracker_exits_when_parent_process_exits(self):
        parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        code = ("import sys,time; from eyetrax_worker import watch_parent; "
                "watch_parent(int(sys.argv[1])); print('ready', flush=True); time.sleep(30)")
        child = subprocess.Popen([sys.executable, "-c", code, str(parent.pid)],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), "ready")
            parent.terminate()
            parent.wait(timeout=10)
            self.assertEqual(child.wait(timeout=10), 0)
        finally:
            if parent.poll() is None:
                parent.terminate()
                parent.wait()
            if child.poll() is None:
                child.terminate()
                child.wait()
            child.stdout.close()
            child.stderr.close()

    def test_calibration_collects_samples_at_each_point(self):
        camera = SimpleNamespace(read=lambda: (True, object()))
        captured = []
        estimator = SimpleNamespace(extract_features=lambda frame: ([1.0, 2.0], False),
                                    train=lambda features, targets: captured.append((features, targets)),
                                    predict=lambda features: [[0, 0]] * len(features))
        clock = iter(i * 0.2 for i in range(1000))
        with patch.object(eyetrax_worker.time, "monotonic", side_effect=lambda: next(clock)), \
                patch.object(eyetrax_worker, "emit"):
            result = eyetrax_worker.calibrate(camera, estimator, 1000, 800)
        features, targets = captured[0]
        self.assertGreaterEqual(len(features), 45)
        self.assertEqual(set(map(tuple, targets)), set(eyetrax_worker.calibration_points(1000, 800)))
        self.assertIn("Accuracy may be poor", result)

    def test_validation_reports_good_and_bad_independent_points(self):
        points = eyetrax_worker.calibration_points(1000, 800)
        validation = [(250, 200), (750, 200), (250, 600), (750, 600)]
        estimator = SimpleNamespace(train=lambda features, targets: None,
                                    predict=lambda features: features)
        groups = [[[x, y]] * 5 for x, y in points + validation]
        with patch.object(eyetrax_worker, "collect_points", side_effect=[groups[:9], groups[9:]]), \
                patch.object(eyetrax_worker, "emit"):
            result = eyetrax_worker.calibrate(None, estimator, 1000, 800)
        self.assertIn("average error 0.0%", result)
        self.assertNotIn("Accuracy may be poor", result)

    def test_validation_rejects_nonfinite_predictions(self):
        groups = [[[1.0, 2.0]] * 5] * 9
        estimator = SimpleNamespace(train=lambda features, targets: None,
                                    predict=lambda features: [[float("nan"), 0]] * len(features))
        with patch.object(eyetrax_worker, "collect_points", side_effect=[groups, groups[:4]]), \
                patch.object(eyetrax_worker, "emit"):
            with self.assertRaisesRegex(RuntimeError, "could not validate"):
                eyetrax_worker.calibrate(None, estimator, 1000, 800)

    def test_calibration_fails_when_face_is_not_detected(self):
        camera = SimpleNamespace(read=lambda: (True, object()))
        estimator = SimpleNamespace(extract_features=lambda frame: (None, False))
        clock = iter(i * 0.5 for i in range(100))
        with patch.object(eyetrax_worker.time, "monotonic", side_effect=lambda: next(clock)), \
                patch.object(eyetrax_worker, "emit"):
            with self.assertRaisesRegex(RuntimeError, "Not enough eye samples"):
                eyetrax_worker.calibrate(camera, estimator, 1000, 800)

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

    @patch("jarvis.gaze_target.auto.WalkControl")
    @patch("jarvis.gaze_target.auto.ControlFromHandle")
    @patch("jarvis.gaze_target.find_gaze_matches")
    @patch("jarvis.gaze_target._accessible")
    @patch("jarvis.gaze_target._unobscured")
    @patch("jarvis.gaze_target._check", return_value=True)
    def test_accessibility_takes_priority_over_text(self, check, unobscured, accessible, ocr, root, walk):
        target = AccessibleTarget((100, 100), (1,), "Library", "ButtonControl", (80, 80, 130, 120), "invoke")
        control = SimpleNamespace(ControlTypeName="ButtonControl", IsEnabled=True, IsOffscreen=False,
                                  Name="Library", BoundingRectangle=SimpleNamespace(left=80, top=80,
                                                                                    right=130, bottom=120),
                                  GetRuntimeId=lambda: (1,))
        walk.return_value = [(control, 1)]
        accessible.return_value = target
        self.assertEqual(find_gaze_target(self.page, (100, 100), self.stop), [target])
        ocr.assert_not_called()
        walk.return_value = [(control, 1)]
        accessible.return_value = None
        fallback = VisualMatch("Library", (80, 80, 130, 120))
        ocr.return_value = [fallback]
        self.assertEqual(find_gaze_target(self.page, (100, 100), self.stop), [fallback])

    @patch("jarvis.gaze_target.auto.WalkControl")
    @patch("jarvis.gaze_target.auto.ControlFromHandle")
    @patch("jarvis.gaze_target._accessible")
    @patch("jarvis.gaze_target._unobscured")
    @patch("jarvis.gaze_target._check", return_value=True)
    def test_nearby_controls_are_sorted_and_hit_tested(self, check, unobscured, accessible, root, walk):
        def control(identity, left, top):
            return SimpleNamespace(ControlTypeName="ButtonControl", IsEnabled=True, IsOffscreen=False,
                                   Name=str(identity), BoundingRectangle=SimpleNamespace(
                                       left=left, top=top, right=left + 20, bottom=top + 20),
                                   GetRuntimeId=lambda: (identity,))
        first = AccessibleTarget((100, 100), (1,), "First", "ButtonControl", (90, 90, 110, 110), "invoke")
        second = AccessibleTarget((120, 100), (2,), "Second", "ButtonControl", (120, 90, 140, 110), "invoke")
        walk.return_value = [(control(2, 120, 90), 1), (control(1, 90, 90), 1),
                             (control(3, 300, 300), 1)]
        accessible.side_effect = [second, first]
        self.assertEqual(find_gaze_target(self.page, (100, 100), self.stop), [first, second])
        self.assertEqual(accessible.call_count, 2)

    @patch("jarvis.visual._recognize")
    @patch("jarvis.visual._check", return_value=True)
    def test_visual_fallback_returns_ambiguous_nearby_text(self, check, recognize):
        recognize.return_value = [[
            {"text": "One", "x": 90, "y": 90, "width": 20, "height": 20},
            {"text": "Two", "x": 120, "y": 90, "width": 20, "height": 20},
        ]]
        self.assertEqual([match.name for match in find_gaze_matches(self.page, (100, 100), self.stop)],
                         ["One", "Two"])

    @patch("jarvis.gaze_target._accessible", return_value=None)
    @patch("jarvis.gaze_target._unobscured")
    @patch("jarvis.gaze_target._check", return_value=True)
    def test_changed_accessible_control_is_not_invoked(self, check, unobscured, accessible):
        target = AccessibleTarget((100, 100), (1,), "Library", "ButtonControl", (80, 80, 130, 120), "invoke")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            invoke_gaze_target(self.page, target, self.stop)


if __name__ == "__main__":
    unittest.main()
