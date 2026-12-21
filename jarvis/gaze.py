import json
import math
import os
import queue
import subprocess
import sys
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
        self.process = None
        self.generation = 0

    def start(self, model, width, height):
        if self.worker and self.worker.is_alive():
            return False
        if not Path(model).is_file():
            raise RuntimeError("The eye-tracking model is missing. See the setup instructions.")
        if width <= 0 or height <= 0:
            raise RuntimeError("The primary display dimensions are invalid.")
        if getattr(sys, "frozen", False):
            executable = Path(sys.executable).parent / "runtime" / "eyetrax" / "eyetrax.exe"
            command = [str(executable)]
        else:
            root = Path(__file__).resolve().parent.parent
            executable = root / ".venv-eyetrax" / "Scripts" / "python.exe"
            command = [str(executable), str(root / "eyetrax_worker.py")]
        if not executable.is_file():
            raise RuntimeError("The EyeTrax runtime is missing. See the setup instructions.")
        command.extend(["--model", str(model), "--width", str(width), "--height", str(height),
                        "--parent", str(os.getpid())])
        self.stop_event.clear()
        with self.lock:
            self.samples.clear()
            self.generation += 1
        self.worker = threading.Thread(target=self._run, args=(command, width, height), daemon=True)
        self.worker.start()
        return True

    def stop(self):
        self.stop_event.set()
        with self.lock:
            self.samples.clear()
            self.generation += 1
            process = self.process
            if process is not None and process.poll() is None:
                process.terminate()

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

    def _run(self, command, width, height):
        process = None
        diagnostics = deque(maxlen=20)
        reported_error = False
        display_point = None
        last_point_time = None
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, encoding="utf-8", errors="replace",
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            with self.lock:
                self.process = process
                if self.stop_event.is_set():
                    process.terminate()
            stderr_reader = threading.Thread(target=lambda: diagnostics.extend(process.stderr),
                                             daemon=True)
            stderr_reader.start()
            for line in process.stdout:
                if self.stop_event.is_set():
                    break
                message = json.loads(line)
                kind, value = message["kind"], message["value"]
                if kind in ("lost", "calibration", "error"):
                    with self.lock:
                        self.samples.clear()
                    display_point = None
                    last_point_time = None
                if kind == "point":
                    x, y = map(float, value)
                    if not (math.isfinite(x) and math.isfinite(y) and 0 <= x < width and 0 <= y < height):
                        with self.lock:
                            self.samples.clear()
                        display_point = None
                        last_point_time = None
                        self.events.put(("lost", "Gaze is unavailable; face the camera."))
                        continue
                    now = time.monotonic()
                    with self.lock:
                        self.samples.append((now, x, y))
                    if display_point is None or now - last_point_time > 0.5:
                        display_point = (x, y)
                    else:
                        distance = math.hypot(x - display_point[0], y - display_point[1])
                        alpha = 0.75 if distance > 60 else 0.2
                        display_point = (display_point[0] + alpha * (x - display_point[0]),
                                         display_point[1] + alpha * (y - display_point[1]))
                    last_point_time = now
                    value = (display_point[0] / width, display_point[1] / height)
                if kind not in ("status", "lost", "calibration", "point", "error"):
                    raise ValueError(f"Unknown EyeTrax event: {kind}")
                if kind == "error":
                    reported_error = True
                self.events.put((kind, value))
            exit_code = process.wait()
            stderr_reader.join(timeout=2)
            if not self.stop_event.is_set() and not reported_error:
                detail = "".join(diagnostics).strip()
                raise RuntimeError(f"EyeTrax stopped unexpectedly (exit {exit_code}). {detail}")
        except Exception as exc:
            if not self.stop_event.is_set():
                self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                process.wait()
                process.stdout.close()
                process.stderr.close()
            with self.lock:
                self.process = None
            self.stop()
            self.events.put(("done", ""))
