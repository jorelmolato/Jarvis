import ctypes
import os
import time
from dataclasses import dataclass

import comtypes
import psutil
import uiautomation as auto

from .intent import normalized
from .visual import _physical_coordinates, mouse_click
from .windows import user32


class PageUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class BrowserPage:
    window: int
    process: int
    document: tuple


@dataclass(frozen=True)
class PageMatch:
    runtime_id: tuple
    name: str
    kind: str
    top: int = 0
    left: int = 0


def _process_matches(handle, chrome_path):
    root = auto.ControlFromHandle(handle)
    if not root or root.ControlTypeName != "WindowControl":
        raise RuntimeError("The Chrome window is no longer available.")
    try:
        actual = psutil.Process(root.ProcessId).exe()
    except (psutil.Error, OSError) as exc:
        raise RuntimeError("Cannot verify the Chrome window.") from exc
    if os.path.normcase(os.path.abspath(actual)) != os.path.normcase(os.path.abspath(chrome_path)):
        raise RuntimeError("The active window is not the configured Chrome application.")
    return root


def _document(root, stop=None):
    documents = []
    pending = [(child, 1) for child in reversed(root.GetChildren())]
    count = 0
    while pending:
        control, depth = pending.pop()
        count += 1
        if stop is not None and stop.is_set():
            return None
        if count > 4000:
            raise RuntimeError("The browser page is too large to inspect safely.")
        if control.ControlTypeName == "DocumentControl":
            if not _visible(control):
                continue
            children = [child for child in control.GetChildren()
                        if child.ControlTypeName == "DocumentControl" and _visible(child)]
            if len(children) == 1:
                documents.append(children[0])
            elif len(children) > 1:
                raise PageUnavailable("Could not identify one accessible browser page.")
            elif control.ClassName not in ("WebView", "ContentsWebView", "NewTabFooterWebView"):
                documents.append(control)
            continue
        if depth < 40:
            pending.extend((child, depth + 1) for child in reversed(control.GetChildren()))
    if len(documents) != 1:
        raise PageUnavailable("Could not identify one accessible browser page. "
                              "Chrome may not be exposing its page contents.")
    return documents[0]


def _visible(control, document=None):
    rect = control.BoundingRectangle
    if control.IsOffscreen or rect.width() <= 0 or rect.height() <= 0:
        return False
    if document is not None:
        intersection = rect.intersect(document.BoundingRectangle)
        return intersection.width() > 0 and intersection.height() > 0
    return True


def capture_page(chrome_path):
    handle = user32.GetForegroundWindow()
    if not handle:
        raise RuntimeError("Select the Chrome window before opening Jarvis.")
    root = _process_matches(handle, chrome_path)
    user32.SendMessageTimeoutW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t,
                                           ctypes.c_uint, ctypes.c_uint, ctypes.POINTER(ctypes.c_size_t)]
    user32.SendMessageTimeoutW.restype = ctypes.c_size_t
    result = ctypes.c_size_t()
    if not user32.SendMessageTimeoutW(handle, 0x003D, 0, 1, 2, 1000, ctypes.byref(result)):
        raise RuntimeError("Cannot request Chrome accessibility support.")
    deadline = time.monotonic() + 2
    while True:
        if user32.GetForegroundWindow() != handle:
            raise RuntimeError("The active window changed; no browser action was performed.")
        try:
            document = _document(root)
            break
        except (PageUnavailable, comtypes.COMError) as exc:
            if time.monotonic() >= deadline:
                raise PageUnavailable("Windows could not identify an accessible Chrome page; "
                                      "select the page and try again.") from exc
            time.sleep(0.1)
    identity = tuple(document.GetRuntimeId())
    if not identity:
        raise RuntimeError("Cannot reliably identify the current browser page.")
    return BrowserPage(handle, root.ProcessId, identity)


def _checked_document(page, chrome_path, panel_window, stop):
    if stop.is_set():
        return None
    foreground = user32.GetForegroundWindow()
    if foreground != page.window and (not panel_window or foreground != panel_window):
        raise RuntimeError("The active window changed; no browser action was performed.")
    if not user32.IsWindow(page.window):
        raise RuntimeError("The original Chrome window is no longer available.")
    root = _process_matches(page.window, chrome_path)
    if root.ProcessId != page.process:
        raise RuntimeError("The Chrome window changed; no browser action was performed.")
    document = _document(root, stop)
    if document is None:
        return None
    if tuple(document.GetRuntimeId()) != page.document:
        raise RuntimeError("The browser page changed; no browser action was performed.")
    return document


def find_matches(page, chrome_path, panel_window, target, stop):
    document = _checked_document(page, chrome_path, panel_window, stop)
    if document is None:
        return []
    requested = normalized(target)
    matches = []
    seen = set()
    for count, (control, _) in enumerate(auto.WalkControl(document, maxDepth=40), 1):
        if stop.is_set():
            return []
        if count > 4000:
            raise RuntimeError("The browser page is too large to inspect safely.")
        if (control.ControlTypeName not in ("HyperlinkControl", "ButtonControl")
                or not _visible(control, document) or not control.IsEnabled):
            continue
        name = " ".join(control.Name.split())
        if not name or len(name) > 160:
            continue
        label = normalized(name)
        if not requested or f" {requested} " not in f" {label} ":
            continue
        identity = tuple(control.GetRuntimeId())
        if not identity or identity in seen or control.GetInvokePattern() is None:
            continue
        seen.add(identity)
        rect = control.BoundingRectangle
        matches.append(PageMatch(identity, name, control.ControlTypeName, rect.top, rect.left))
    exact = [match for match in matches if normalized(match.name) == requested]
    return sorted(exact or matches, key=lambda match: (match.top, match.left))


@_physical_coordinates()
def invoke_match(page, chrome_path, panel_window, selected, stop, *, button="left"):
    if button not in ("left", "right", "middle"):
        raise ValueError("Unsupported mouse button.")
    if button == "middle" and selected.kind != "HyperlinkControl":
        raise ValueError("Only links can be opened in a new tab.")
    if button != "left" and panel_window and user32.GetForegroundWindow() == panel_window:
        if not user32.SetForegroundWindow(page.window):
            raise RuntimeError("Cannot return to Chrome; nothing was clicked.")
    document = _checked_document(page, chrome_path, panel_window, stop)
    if document is None:
        return False
    for count, (control, _) in enumerate(auto.WalkControl(document, maxDepth=40), 1):
        if stop.is_set():
            return False
        if count > 4000:
            raise RuntimeError("The browser page is too large to inspect safely.")
        if tuple(control.GetRuntimeId()) != selected.runtime_id:
            continue
        if (control.ControlTypeName != selected.kind or " ".join(control.Name.split()) != selected.name
                or not _visible(control, document) or not control.IsEnabled):
            raise RuntimeError("The selected page element changed; nothing was clicked.")
        rect = control.BoundingRectangle
        if (rect.top, rect.left) != (selected.top, selected.left):
            raise RuntimeError("The selected page element moved; nothing was clicked.")
        if button != "left":
            intersection = rect.intersect(document.BoundingRectangle)
            if intersection.width() <= 0 or intersection.height() <= 0:
                raise RuntimeError("The selected page element is not visible; nothing was clicked.")
            if stop.is_set():
                return False
            x = (intersection.left + intersection.right) // 2
            y = (intersection.top + intersection.bottom) // 2
            return mouse_click(page.window, x, y, button)
        pattern = control.GetInvokePattern()
        if pattern is None:
            raise RuntimeError("The selected page element cannot be activated.")
        if stop.is_set():
            return False
        if not pattern.Invoke(waitTime=0):
            raise RuntimeError("Windows could not activate the selected page element.")
        return True
    raise RuntimeError("The selected page element is no longer present; nothing was clicked.")
