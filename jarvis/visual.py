import base64
import ctypes
import json
import os
import subprocess
from ctypes import wintypes
from contextlib import contextmanager
from dataclasses import dataclass

import psutil
import uiautomation as auto

from .intent import normalized
from .windows import INPUT, MOUSEINPUT, user32

user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p


@contextmanager
def _physical_coordinates():
    previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    if not previous:
        raise RuntimeError("Cannot determine physical screen coordinates; nothing was clicked.")
    try:
        yield
    finally:
        user32.SetThreadDpiAwarenessContext(previous)


@dataclass(frozen=True)
class VisualWindow:
    window: int
    process: int
    bounds: tuple
    executable: str


@dataclass(frozen=True)
class VisualMatch:
    name: str
    bounds: tuple
    kind: str = "visual"


def _bounds(handle):
    rect = wintypes.RECT()
    if not user32.GetWindowRect(handle, ctypes.byref(rect)):
        raise RuntimeError("Cannot identify the active window position.")
    return (rect.left, rect.top, rect.right, rect.bottom)


@_physical_coordinates()
def capture_visual():
    handle = user32.GetForegroundWindow()
    if not handle:
        raise RuntimeError("Select an application window first.")
    root = auto.ControlFromHandle(handle)
    if not root:
        raise RuntimeError("Cannot inspect the active window.")
    try:
        executable = psutil.Process(root.ProcessId).exe()
    except (psutil.Error, OSError) as exc:
        raise RuntimeError("Cannot verify the active window.") from exc
    bounds = _bounds(handle)
    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1] or user32.IsIconic(handle):
        raise RuntimeError("Restore the application window before clicking.")
    return VisualWindow(handle, root.ProcessId, bounds, executable)


def _check(page, stop):
    if stop.is_set():
        return False
    if user32.GetForegroundWindow() != page.window or not user32.IsWindow(page.window):
        raise RuntimeError("The active window changed; nothing was clicked.")
    root = auto.ControlFromHandle(page.window)
    if not root or root.ProcessId != page.process or _bounds(page.window) != page.bounds:
        raise RuntimeError("The application window changed or moved; nothing was clicked.")
    return True


_OCR = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public class JarvisDpi { [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value); }'
if (-not [JarvisDpi]::SetProcessDpiAwarenessContext([IntPtr](-4))) {
    throw 'Cannot enable physical screen coordinates.'
}
Add-Type -AssemblyName System.Runtime.WindowsRuntime
Add-Type -AssemblyName System.Drawing
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
function Await($operation, $type) {
    $method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $task = $method.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$bitmap = New-Object System.Drawing.Bitmap WIDTH,HEIGHT
$graphics = [System.Drawing.Graphics]::FromImage($bitmap)
$stream = New-Object System.IO.MemoryStream
try {
    $graphics.CopyFromScreen(LEFT,TOP,0,0,$bitmap.Size)
    $bitmap.Save($stream,[System.Drawing.Imaging.ImageFormat]::Png)
    $stream.Position = 0
    $random = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($random)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $image = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if (-not $engine) { throw 'No Windows OCR language is installed.' }
    $result = Await ($engine.RecognizeAsync($image)) ([Windows.Media.Ocr.OcrResult])
    $lines = @($result.Lines | ForEach-Object {
        ,@($_.Words | ForEach-Object {
            @{text=$_.Text; x=$_.BoundingRect.X; y=$_.BoundingRect.Y;
              width=$_.BoundingRect.Width; height=$_.BoundingRect.Height}
        })
    })
    ConvertTo-Json -InputObject $lines -Depth 5 -Compress
} finally {
    $graphics.Dispose()
    $bitmap.Dispose()
    $stream.Dispose()
}
"""


def _recognize(bounds):
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    if width > 4096 or height > 4096:
        raise RuntimeError("The application window is too large for Windows text recognition.")
    script = (_OCR.replace("WIDTH", str(width)).replace("HEIGHT", str(height))
              .replace("LEFT", str(left)).replace("TOP", str(top)))
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    try:
        result = subprocess.run(
            [os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
             "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Windows text recognition could not run.") from exc
    if result.returncode:
        raise RuntimeError("Windows text recognition failed; check the installed Windows OCR language.")
    try:
        return json.loads(result.stdout.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise RuntimeError("Windows text recognition returned an invalid result.") from exc


@_physical_coordinates()
def find_visual_matches(page, target, stop):
    if not _check(page, stop):
        return []
    lines = _recognize(page.bounds)
    if not _check(page, stop):
        return []
    requested = normalized(target)
    matches = []
    for line in lines:
        for start in range(len(line)):
            for end in range(start + 1, len(line) + 1):
                words = line[start:end]
                name = " ".join(word["text"] for word in words)
                if normalized(name) != requested:
                    continue
                x1 = min(word["x"] for word in words)
                y1 = min(word["y"] for word in words)
                x2 = max(word["x"] + word["width"] for word in words)
                y2 = max(word["y"] + word["height"] for word in words)
                matches.append(VisualMatch(name, (x1, y1, x2, y2)))
    return sorted(matches, key=lambda match: (match.bounds[1], match.bounds[0]))


@_physical_coordinates()
def find_gaze_matches(page, point, stop):
    if not _check(page, stop):
        return []
    x, y = point
    left, top, right, bottom = page.bounds
    if not (left <= x < right and top <= y < bottom):
        raise RuntimeError("The gaze point is outside the active window.")
    lines = _recognize(page.bounds)
    if not _check(page, stop):
        return []
    matches = []
    for line in lines:
        for word in line:
            x1, y1 = word["x"], word["y"]
            x2, y2 = x1 + word["width"], y1 + word["height"]
            dx = max(x1 - (x - left), 0, (x - left) - x2)
            dy = max(y1 - (y - top), 0, (y - top) - y2)
            if dx * dx + dy * dy <= 60 * 60:
                matches.append(VisualMatch(word["text"], (x1, y1, x2, y2)))
    return sorted(matches, key=lambda match: (match.bounds[1], match.bounds[0]))


def mouse_click(window, x, y, button):
    if button not in ("left", "right", "middle"):
        raise ValueError("Unsupported mouse button.")
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    under = user32.WindowFromPoint(wintypes.POINT(x, y))
    if (user32.GetForegroundWindow() != window or not under
            or user32.GetAncestor(under, 2) != window):
        raise RuntimeError("The target is obscured; nothing was clicked.")
    vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
    if not (vx <= x < vx + vw and vy <= y < vy + vh) or vw < 2 or vh < 2:
        raise RuntimeError("The target is outside the desktop; nothing was clicked.")
    dx, dy = round((x - vx) * 65535 / (vw - 1)), round((y - vy) * 65535 / (vh - 1))
    flags = 0x8000 | 0x4000
    down, up = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010),
                "middle": (0x0020, 0x0040)}[button]
    inputs = (INPUT * 3)(
        INPUT(type=0, mi=MOUSEINPUT(dx, dy, 0, flags | 0x0001, 0, 0)),
        INPUT(type=0, mi=MOUSEINPUT(dx, dy, 0, flags | down, 0, 0)),
        INPUT(type=0, mi=MOUSEINPUT(dx, dy, 0, flags | up, 0, 0)),
    )
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    sent = user32.SendInput(len(inputs), inputs, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        if sent > 1:
            release = (INPUT * 1)(INPUT(type=0, mi=MOUSEINPUT(dx, dy, 0, flags | up, 0, 0)))
            if user32.SendInput(1, release, ctypes.sizeof(INPUT)) != 1:
                raise RuntimeError("Mouse input failed and the button could not be released.")
        raise RuntimeError("Windows did not accept the complete mouse click.")
    return True


@_physical_coordinates()
def invoke_visual_match(page, selected, stop, *, button="left"):
    if not _check(page, stop):
        return False
    matches = find_visual_matches(page, selected.name, stop)
    if stop.is_set():
        return False
    if selected not in matches:
        raise RuntimeError("The selected text changed or moved; nothing was clicked.")
    left, top, right, bottom = selected.bounds
    x = page.bounds[0] + int((left + right) / 2)
    y = page.bounds[1] + int((top + bottom) / 2)
    if not _check(page, stop):
        return False
    return mouse_click(page.window, x, y, button)
