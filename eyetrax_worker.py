import argparse
import json
import os
import sys
import threading
import time


def emit(kind, value):
    print(json.dumps({"kind": kind, "value": value}), flush=True)


def watch_parent(parent_pid):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x00100000, False, parent_pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    def wait():
        result = kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        kernel32.CloseHandle(handle)
        if result == 0:
            os._exit(0)
        emit("error", "Could not monitor the Jarvis process.")
        os._exit(1)

    threading.Thread(target=wait, daemon=True).start()


def calibration_points(width, height):
    order = ((1, 1), (0, 0), (2, 0), (0, 2), (2, 2),
             (1, 0), (0, 1), (2, 1), (1, 2))
    return [(round(width * (0.1 + col * 0.4)), round(height * (0.1 + row * 0.4)))
            for row, col in order]


def calibrate(camera, estimator, width, height):
    import numpy as np

    features, targets = [], []
    emit("status", "Follow each calibration dot and keep your face visible.")
    for x, y in calibration_points(width, height):
        emit("calibration", [x / width, y / height])
        started = time.monotonic()
        count = 0
        while True:
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError("The camera stopped providing frames.")
            elapsed = time.monotonic() - started
            if elapsed >= 0.8:
                feature, blink = estimator.extract_features(frame)
                if feature is not None and not blink:
                    features.append(feature)
                    targets.append([x, y])
                    count += 1
            if elapsed >= 1.8 and count >= 5:
                break
            if elapsed >= 5:
                raise RuntimeError("Not enough eye samples for calibration. Face the camera and try again.")
    estimator.train(np.asarray(features), np.asarray(targets))


def run(model, width, height, check=False):
    if not check:
        emit("status", "Starting EyeTrax...")
    import cv2
    import numpy as np
    from eyetrax import GazeEstimator
    import eyetrax.models.ridge

    estimator = GazeEstimator(face_landmarker_model=model)
    camera = None
    try:
        if check:
            estimator.train(np.array([[0., 0.], [1., 1.], [2., 2.]]),
                            np.array([[0., 0.], [1., 1.], [2., 2.]]))
            estimator.predict([[1., 1.]])
            emit("ready", "EyeTrax model initialized.")
            return
        emit("status", "Opening the default camera...")
        camera = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        if not camera.isOpened():
            raise RuntimeError("Cannot open the default camera for eye tracking.")
        calibrate(camera, estimator, width, height)
        emit("status", "Eye tracking ready. Look at a control and say click.")
        lost = False
        while True:
            ok, frame = camera.read()
            if not ok:
                raise RuntimeError("The camera stopped providing frames.")
            feature, blink = estimator.extract_features(frame)
            if feature is None or blink:
                if not lost:
                    emit("lost", "Gaze unavailable; face the camera.")
                    lost = True
                continue
            x, y = estimator.predict([feature])[0]
            emit("point", [float(x), float(y)])
            lost = False
    finally:
        if camera is not None:
            camera.release()
        estimator.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--width", type=int, default=1)
    parser.add_argument("--height", type=int, default=1)
    parser.add_argument("--parent", type=int)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.width <= 0 or args.height <= 0:
        parser.error("Display dimensions must be positive.")
    try:
        if not args.check:
            if not args.parent or args.parent <= 0:
                raise ValueError("A valid parent process is required.")
            watch_parent(args.parent)
        run(args.model, args.width, args.height, args.check)
    except Exception as exc:
        emit("error", f"{type(exc).__name__}: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
