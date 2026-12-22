import threading
import unittest
from unittest.mock import patch

import comtypes
import uiautomation as auto

from jarvis.browser import BrowserPage, PageMatch, _document, capture_page, find_matches, invoke_match


class Control:
    def __init__(self, kind, name="", identity=(), *, rect=(0, 0, 100, 100),
                 children=(), class_name="", offscreen=False, enabled=True):
        self.ControlTypeName = kind
        self.Name = name
        self.identity = identity
        self.BoundingRectangle = auto.Rect(*rect)
        self.children = list(children)
        self.ClassName = class_name
        self.IsOffscreen = offscreen
        self.IsEnabled = enabled
        self.invocations = 0

    def GetChildren(self):
        return self.children

    def GetRuntimeId(self):
        return self.identity

    def GetInvokePattern(self):
        return self

    def Invoke(self, waitTime=0):
        self.invocations += 1
        return True


def walk(control, maxDepth):
    yield control, 0
    for child in control.children:
        yield child, 1


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.page = BrowserPage(10, 20, (30,))

    def test_selects_single_nonempty_document_not_hidden_chrome_views(self):
        page = Control("DocumentControl", identity=(30,))
        wrapper = Control("DocumentControl", children=[page], class_name="WebView")
        hidden = Control("DocumentControl", class_name="WebView", rect=(0, 0, 0, 0))
        root = Control("WindowControl", children=[hidden, wrapper])
        self.assertIs(_document(root), page)
        root.children.append(Control("DocumentControl", children=[Control("DocumentControl")],
                                     class_name="WebView"))
        with self.assertRaisesRegex(RuntimeError, "one accessible browser page"):
            _document(root)

    @patch("jarvis.browser.time.sleep")
    @patch("jarvis.browser._document")
    @patch("jarvis.browser._process_matches")
    @patch("jarvis.browser.user32.SendMessageTimeoutW", return_value=1)
    @patch("jarvis.browser.user32.GetForegroundWindow", return_value=10)
    def test_capture_retries_transient_accessibility_error(self, foreground, signal, process, document, sleep):
        root = Control("WindowControl")
        root.ProcessId = 20
        process.return_value = root
        document.side_effect = [comtypes.COMError(-1, "temporary", None),
                                Control("DocumentControl", identity=(30,))]
        self.assertEqual(capture_page("chrome"), self.page)
        self.assertEqual(document.call_count, 2)

    @patch("jarvis.browser.auto.WalkControl", side_effect=walk)
    @patch("jarvis.browser._checked_document")
    def test_exact_matches_win_duplicates_are_ordered_and_hidden_items_excluded(self, checked, walk_mock):
        earlier = Control("HyperlinkControl", "Movie", (1,), rect=(10, 10, 30, 30))
        later = Control("HyperlinkControl", "Movie", (2,), rect=(10, 40, 30, 60))
        longer = Control("ButtonControl", "Movie trailer", (3,))
        hidden = Control("HyperlinkControl", "Movie", (4,), rect=(0, 0, 0, 0))
        checked.return_value = Control("DocumentControl", children=[later, longer, hidden, earlier])
        matches = find_matches(self.page, "chrome", None, "movie", self.stop)
        self.assertEqual([item.runtime_id for item in matches], [(1,), (2,)])

    @patch("jarvis.browser.auto.WalkControl", side_effect=walk)
    @patch("jarvis.browser._checked_document")
    def test_changed_moved_or_cancelled_element_is_not_invoked(self, checked, walk_mock):
        link = Control("HyperlinkControl", "Movie", (1,), rect=(10, 10, 30, 30))
        checked.return_value = Control("DocumentControl", children=[link])
        match = PageMatch((1,), "Movie", "HyperlinkControl", 10, 10)
        link.Name = "Different"
        with self.assertRaisesRegex(RuntimeError, "changed"):
            invoke_match(self.page, "chrome", None, match, self.stop)
        link.Name = "Movie"
        link.BoundingRectangle = auto.Rect(10, 20, 30, 40)
        with self.assertRaisesRegex(RuntimeError, "moved"):
            invoke_match(self.page, "chrome", None, match, self.stop)
        self.stop.set()
        self.assertFalse(invoke_match(self.page, "chrome", None, match, self.stop))
        self.assertEqual(link.invocations, 0)

    @patch("jarvis.browser.mouse_click", return_value=True)
    @patch("jarvis.browser.auto.WalkControl", side_effect=walk)
    @patch("jarvis.browser._checked_document")
    def test_pointer_actions_recheck_element_and_allow_only_links_for_new_tab(self, checked, walk_mock, click):
        link = Control("HyperlinkControl", "Movie", (1,), rect=(10, 10, 30, 30))
        checked.return_value = Control("DocumentControl", children=[link])
        match = PageMatch((1,), "Movie", "HyperlinkControl", 10, 10)
        self.assertTrue(invoke_match(self.page, "chrome", None, match, self.stop, button="middle"))
        click.assert_called_once_with(10, 20, 20, "middle")
        click.reset_mock()
        link.Name = "Changed"
        with self.assertRaisesRegex(RuntimeError, "changed"):
            invoke_match(self.page, "chrome", None, match, self.stop, button="right")
        with self.assertRaisesRegex(ValueError, "Only links"):
            invoke_match(self.page, "chrome", None, PageMatch((2,), "Button", "ButtonControl"),
                         self.stop, button="middle")
        click.assert_not_called()

    @patch("jarvis.browser._document")
    @patch("jarvis.browser._process_matches")
    @patch("jarvis.browser.user32.IsWindow", return_value=True)
    @patch("jarvis.browser.user32.GetForegroundWindow", return_value=10)
    def test_rejects_changed_document_and_foreground(self, foreground, is_window, process, document):
        root = Control("WindowControl")
        root.ProcessId = 20
        process.return_value = root
        document.return_value = Control("DocumentControl", identity=(31,))
        with self.assertRaisesRegex(RuntimeError, "page changed"):
            find_matches(self.page, "chrome", None, "movie", self.stop)
        foreground.return_value = 99
        with self.assertRaisesRegex(RuntimeError, "active window changed"):
            find_matches(self.page, "chrome", 11, "movie", self.stop)


if __name__ == "__main__":
    unittest.main()
