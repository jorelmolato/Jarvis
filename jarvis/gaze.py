import math
import os
import queue
import threading
import time
from collections import deque
from pathlib import Path


class GazeTracker:
    def __init__(self):
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.samples = deque(maxlen=6)
        self.worker = None
        self.generation = 0

    def start(self, model, width, height):
        if self.worker and self.worker.is_alive():
            return False
        if not Path(model).is_file():
            raise RuntimeError("The eye-tracking model is missing. See the setup instructions.")
        self.stop_event.clear()
        with self.lock:
            self.samples.clear()
            self.generation += 1
        self.worker = threading.Thread(target=self._run, args=(str(model), width, height), daemon=True)
        self.worker.start()
        return True

    def stop(self):
        self.stop_event.set()
        with self.lock:
            self.samples.clear()
            self.generation += 1

    def snapshot(self):
        with self.lock:
            if self.stop_event.is_set():
                raise RuntimeError("Eye tracking is stopped.")
            samples = list(self.samples)
            generation = self.generation
        now = time.monotonic()
        if len(samples) < 4 or now - samples[-1][0] > 0.5 or now - samples[0][0] > 1.5:
            raise RuntimeError("Gaze is unavailable or unstable; look at a target and try again.")
        x = sum(sample[1] for sample in samples) / len(samples)
        y = sum(sample[2] for sample in samples) / len(samples)
        if max(math.hypot(sample[1] - x, sample[2] - y) for sample in samples) > 60:
            raise RuntimeError("Gaze is unstable; look at a target and try again.")
        return (round(x), round(y)), generation

    def is_current(self, generation):
        with self.lock:
            return not self.stop_event.is_set() and self.generation == generation

    def _run(self, model, width, height):
        camera = None
        tracker = None
        try:
            import cv2
            from eyeGestures import EyeGestures_v4

            os.environ["EYEGESTURES_FACE_LANDMARKER_MODEL"] = model
            tracker = EyeGestures_v4()
            camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
            if not camera.isOpened():
                raise RuntimeError("Cannot open the default camera for eye tracking.")
            self.events.put(("status", "Follow the calibration dot with your eyes."))
            state = None
            while not self.stop_event.is_set():
                ok, frame = camera.read()
                if self.stop_event.is_set():
                    break
                if not ok:
                    raise RuntimeError("The camera stopped providing frames.")
                point, calibrating, target = tracker.step(frame, width, height)
                if self.stop_event.is_set():
                    break
                now = time.monotonic()
                if point is None or calibrating is None:
                    with self.lock:
                        self.samples.clear()
                    if state != "lost":
                        state = "lost"
                        self.events.put(("lost", "Face not detected; face the camera."))
                    continue
                if calibrating:
                    if state != "calibration":
                        state = "calibration"
                        self.events.put(("status", "Follow the calibration dot with your eyes."))
                    with self.lock:
                        self.samples.clear()
                    self.events.put(("calibration", (target[0] / width, target[1] / height)))
                else:
                    if state != "point":
                        state = "point"
                        self.events.put(("status", "Eye tracking ready. Look at a control and say click."))
                    x, y = float(point[0]), float(point[1])
                    if not (math.isfinite(x) and math.isfinite(y) and 0 <= x < width and 0 <= y < height):
                        with self.lock:
                            self.samples.clear()
                        state = "lost"
                        self.events.put(("lost", "Gaze is unavailable; face the camera."))
                        continue
                    with self.lock:
                        self.samples.append((now, x, y))
                    self.events.put(("point", (x / width, y / height)))
        except Exception as exc:
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            if camera is not None:
                camera.release()
            if tracker is not None:
                tracker.finder.face_landmarker.close()
            self.stop()
            self.events.put(("done", ""))
