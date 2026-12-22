from dataclasses import dataclass
from ctypes import wintypes

import uiautomation as auto

from .visual import _check, _physical_coordinates, find_gaze_matches, invoke_visual_match, mouse_click
from .windows import user32

user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND


def _unobscured(page, point):
    handle = user32.WindowFromPoint(wintypes.POINT(*point))
    if not handle or user32.GetAncestor(handle, 2) != page.window:
        raise RuntimeError("The gaze target is obscured; nothing was clicked.")


@dataclass(frozen=True)
class AccessibleTarget:
    point: tuple
    identity: tuple
    name: str
    kind: str
    bounds: tuple
    pattern: str


def _accessible(point):
    control = auto.ControlFromPoint(*point)
    for _ in range(12):
        if control is None or control.ControlTypeName == "WindowControl":
            return None
        if (control.ControlTypeName in ("ButtonControl", "HyperlinkControl", "MenuItemControl", "TabItemControl")
                and control.IsEnabled and not control.IsOffscreen and control.Name.strip()):
            pattern = ("invoke" if control.GetPattern(auto.PatternId.InvokePattern) is not None else
                       "select" if control.ControlTypeName == "TabItemControl" and
                       control.GetPattern(auto.PatternId.SelectionItemPattern) is not None else "")
            rect = control.BoundingRectangle
            identity = tuple(control.GetRuntimeId())
            if pattern and identity and rect.left <= point[0] < rect.right and rect.top <= point[1] < rect.bottom:
                return AccessibleTarget(point, identity, control.Name.strip(), control.ControlTypeName,
                                        (rect.left, rect.top, rect.right, rect.bottom), pattern)
        control = control.GetParentControl()
    return None


@_physical_coordinates()
def find_gaze_target(page, point, stop):
    if not _check(page, stop):
        return []
    x, y = point
    if not (page.bounds[0] <= x < page.bounds[2] and page.bounds[1] <= y < page.bounds[3]):
        raise RuntimeError("The gaze point is outside the active window.")
    _unobscured(page, point)
    root = auto.ControlFromHandle(page.window)
    if not root:
        raise RuntimeError("Cannot inspect the active window.")
    targets = []
    seen = set()
    for count, (control, _) in enumerate(auto.WalkControl(root, maxDepth=40), 1):
        if stop.is_set():
            return []
        if count > 4000:
            raise RuntimeError("The application has too many controls to inspect safely.")
        if (control.ControlTypeName not in ("ButtonControl", "HyperlinkControl", "MenuItemControl", "TabItemControl")
                or not control.IsEnabled or control.IsOffscreen or not control.Name.strip()):
            continue
        rect = control.BoundingRectangle
        left, top = max(rect.left, page.bounds[0]), max(rect.top, page.bounds[1])
        right, bottom = min(rect.right, page.bounds[2]), min(rect.bottom, page.bounds[3])
        if left >= right or top >= bottom:
            continue
        px, py = max(left, min(x, right - 1)), max(top, min(y, bottom - 1))
        if (px - x) ** 2 + (py - y) ** 2 > 60 ** 2:
            continue
        identity = tuple(control.GetRuntimeId())
        if not identity or identity in seen:
            continue
        target = _accessible((px, py))
        if target is not None and target.identity == identity:
            seen.add(identity)
            targets.append(target)
    if not _check(page, stop):
        return []
    if targets:
        return sorted(targets, key=lambda target: (target.bounds[1], target.bounds[0]))
    return find_gaze_matches(page, point, stop)


@_physical_coordinates()
def invoke_gaze_target(page, target, stop, *, button="left"):
    if not isinstance(target, AccessibleTarget):
        return invoke_visual_match(page, target, stop, button=button)
    if not _check(page, stop):
        return False
    _unobscured(page, target.point)
    if _accessible(target.point) != target:
        raise RuntimeError("The selected control changed; nothing was clicked.")
    if button == "right":
        if not _check(page, stop):
            return False
        return mouse_click(page.window, *target.point, button)
    if button != "left":
        raise ValueError("Unsupported gaze click.")
    control = auto.ControlFromPoint(*target.point)
    for _ in range(12):
        if control is None:
            break
        if tuple(control.GetRuntimeId()) == target.identity:
            if not _check(page, stop):
                return False
            pattern_id = (auto.PatternId.InvokePattern if target.pattern == "invoke"
                          else auto.PatternId.SelectionItemPattern)
            pattern = control.GetPattern(pattern_id)
            activated = (pattern is not None and
                         (pattern.Invoke(waitTime=0) if target.pattern == "invoke" else pattern.Select(waitTime=0)))
            if not activated:
                raise RuntimeError("Windows could not activate the selected control.")
            return True
        control = control.GetParentControl()
    raise RuntimeError("The selected control disappeared; nothing was clicked.")
