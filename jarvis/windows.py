import ctypes
import os
import re
import subprocess
import time
from ctypes import wintypes
from dataclasses import dataclass, field

import comtypes
import comtypes.client
import uiautomation as auto
import psutil

from .intent import normalized


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [("type", wintypes.DWORD), ("union", INPUTUNION)]


@dataclass(frozen=True)
class Target:
    window: int
    runtime_id: tuple
    label: str = field(compare=False)
    is_password: bool = False


def focused_target():
    window = user32.GetForegroundWindow()
    control = auto.GetFocusedControl()
    if not window or not control:
        raise RuntimeError("Click inside an accessible text field in the active window first. "
                           "In Chrome, enable page accessibility if the field is not detected.")
    pattern = control.GetPattern(auto.PatternId.ValuePattern)
    if pattern is not None:
        editable = not pattern.IsReadOnly
    else:
        text_pattern = control.GetPattern(auto.PatternId.TextPattern)
        editable = (text_pattern is not None
                    and text_pattern.DocumentRange.GetAttributeValue(auto.TextAttributeId.IsReadOnlyAttribute) is False)
    if not editable or not control.IsEnabled:
        raise RuntimeError("The selected field is not accessible and editable.")
    is_password = bool(control.IsPassword)
    label = "" if is_password else control.Name.strip()
    runtime_id = tuple(control.GetRuntimeId())
    if not runtime_id:
        raise RuntimeError("Cannot reliably identify the selected field.")
    return Target(window, runtime_id, label or "selected field", is_password)


def find_installed_app(name):
    try:
        shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
        folder = shell.NameSpace("shell:AppsFolder")
        if folder is None:
            raise RuntimeError("Windows could not open the installed applications list.")
        items = folder.Items()
        matches = {}
        for index in range(items.Count):
            item = items.Item(index)
            if normalized(item.Name) == normalized(name):
                identity = item.Path
                if not isinstance(identity, str) or not identity:
                    raise RuntimeError(f"Windows could not identify the installed app {name}.")
                matches[identity.casefold()] = item
        if len(matches) > 1:
            raise RuntimeError(f"More than one installed app is named {name}; use a more specific name.")
        return next(iter(matches.values()), None)
    except comtypes.COMError as exc:
        raise RuntimeError("Windows could not inspect installed applications.") from exc


def launch_installed_app(item):
    try:
        item.InvokeVerb("open")
    except comtypes.COMError as exc:
        raise RuntimeError("Windows could not open the selected application.") from exc


def launch(path):
    if not os.path.isfile(path) or not path.lower().endswith(".exe"):
        raise RuntimeError("The configured application is not an executable file.")
    subprocess.Popen([path], close_fds=True)


def open_website(chrome_path, host, stop):
    labels = host.split(".")
    if (len(host) > 253 or len(labels) < 2
            or not re.fullmatch(r"[a-z]{2,63}", labels[-1])
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in labels[:-1])):
        raise ValueError("The website domain is not valid.")
    if not os.path.isfile(chrome_path) or not chrome_path.lower().endswith(".exe"):
        raise RuntimeError("The configured Chrome application is not an executable file.")
    if stop.is_set():
        return False
    subprocess.Popen([chrome_path, "https://" + host], close_fds=True)
    return True


def _key(vk, up=False):
    return INPUT(type=1, ki=KEYBDINPUT(vk, 0, 2 if up else 0, 0, 0))


def _send(inputs):
    array = (type(inputs[0]) * len(inputs))(*inputs)
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    sent = user32.SendInput(len(array), array, ctypes.sizeof(inputs[0]))
    if sent != len(array):
        raise RuntimeError("Windows did not accept all keyboard input; check the target.")


def new_chrome_tab(chrome_path, stop, open_if_missing=False):
    path = os.path.normcase(os.path.abspath(chrome_path))
    found = []

    def visit(control, depth):
        if control.ControlTypeName != "WindowControl" or not control.NativeWindowHandle:
            return
        try:
            executable = psutil.Process(control.ProcessId).exe()
        except (psutil.Error, OSError):
            return
        if os.path.normcase(os.path.abspath(executable)) == path:
            found.append(control.NativeWindowHandle)

    def find_windows():
        found.clear()
        for control in auto.GetRootControl().GetChildren():
            visit(control, 0)

    find_windows()
    if not found and open_if_missing and not stop.is_set():
        launch(chrome_path)
        deadline = time.monotonic() + 15
        while not found and not stop.is_set() and time.monotonic() < deadline:
            stop.wait(0.25)
            find_windows()
    if stop.is_set():
        return False
    if not found:
        raise RuntimeError("No accessible Chrome window is open. Open Chrome first.")
    foreground = user32.GetForegroundWindow()
    handle = foreground if foreground in found else found[0]
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, 9)
    if not user32.SetForegroundWindow(handle):
        raise RuntimeError("Windows could not bring Chrome to the foreground.")
    time.sleep(0.15)
    if user32.GetForegroundWindow() != handle:
        raise RuntimeError("Chrome is not in the foreground; no keys were sent.")
    if stop.is_set():
        return False
    try:
        _send([_key(0x11), _key(0x54), _key(0x54, True), _key(0x11, True)])
    except RuntimeError:
        try:
            _send([_key(0x54, True), _key(0x11, True)])
        except RuntimeError as release_error:
            raise RuntimeError("Keyboard input failed and modifier keys could not be released.") from release_error
        raise
    return True


def dictate(target, text, stop):
    current = focused_target()
    if current != target:
        raise RuntimeError("The selected field or foreground window changed; no text was entered.")
    if not user32.IsWindow(target.window):
        raise RuntimeError("The selected window is no longer available.")
    inputs = []
    encoded = text.encode("utf-16-le")
    for index in range(0, len(encoded), 2):
        code = int.from_bytes(encoded[index:index + 2], "little")
        down = _key(0)
        down.ki.wScan = code
        down.ki.dwFlags = 0x0004
        up = _key(0)
        up.ki.wScan = code
        up.ki.dwFlags = 0x0004 | 0x0002
        inputs.extend((down, up))
    if stop.is_set():
        return False
    _send(inputs)
    return True
