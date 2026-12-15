import threading
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from jarvis import windows


class WindowSafetyTests(unittest.TestCase):
    def setUp(self):
        self.target = windows.Target(123, (1, 2), "Message")
        self.stop = threading.Event()

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.focused_target")
    def test_refuses_changed_field(self, focused, send):
        focused.return_value = windows.Target(123, (1, 3), "Message")
        with self.assertRaises(RuntimeError):
            windows.dictate(self.target, "hello", self.stop, [], {})
        send.assert_not_called()

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.user32.IsWindow", return_value=True)
    @patch("jarvis.windows.focused_target")
    def test_stopped_dictation_never_sends_input(self, focused, is_window, send):
        focused.return_value = self.target
        self.stop.set()
        self.assertFalse(windows.dictate(self.target, "hello", self.stop, [], {}))
        send.assert_not_called()

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.user32.IsWindow", return_value=True)
    @patch("jarvis.windows.focused_target")
    def test_dictation_produces_unicode_key_pairs(self, focused, is_window, send):
        focused.return_value = self.target
        self.assertTrue(windows.dictate(self.target, "A", self.stop, [], {}))
        inputs = send.call_args.args[0]
        self.assertEqual([(i.ki.wScan, i.ki.dwFlags) for i in inputs],
                         [(ord("A"), 4), (ord("A"), 6)])

    @patch("jarvis.windows.auto.GetFocusedControl")
    @patch("jarvis.windows.user32.GetForegroundWindow", return_value=123)
    def test_password_or_unlabeled_fields_are_refused(self, foreground, focused):
        control = Mock(ControlTypeName="EditControl", IsPassword=True)
        focused.return_value = control
        with self.assertRaisesRegex(RuntimeError, "password"):
            windows.focused_target([], {})
        control.IsPassword = False
        control.Name = ""
        control.GetValuePattern.return_value.IsReadOnly = False
        with self.assertRaisesRegex(RuntimeError, "label"):
            windows.focused_target([], {})

    @patch("jarvis.windows.psutil.Process")
    @patch("jarvis.windows.auto.GetFocusedControl")
    @patch("jarvis.windows.user32.GetForegroundWindow", return_value=123)
    def test_only_explicitly_approved_app_and_label_are_accepted(self, foreground, focused, process):
        control = Mock(ControlTypeName="EditControl", IsPassword=False, Name="Search", ProcessId=123)
        control.GetValuePattern.return_value.IsReadOnly = False
        control.GetRuntimeId.return_value = [1, 2]
        focused.return_value = control
        process.return_value.exe.return_value = "C:\\chrome.exe"
        apps = {"chrome": "C:\\chrome.exe"}
        with self.assertRaisesRegex(RuntimeError, "not approved"):
            windows.focused_target([], apps)
        self.assertEqual(windows.focused_target([{"app": "chrome", "label": "Search"}], apps),
                         self.target.__class__(123, (1, 2), "Search"))

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.time.sleep")
    @patch("jarvis.windows.user32.SetForegroundWindow", return_value=True)
    @patch("jarvis.windows.user32.IsIconic", return_value=False)
    @patch("jarvis.windows.user32.GetForegroundWindow", return_value=123)
    @patch("jarvis.windows.psutil.Process")
    @patch("jarvis.windows.auto.GetRootControl")
    def test_new_tab_targets_verified_chrome_window(self, root, process, foreground, iconic, activate, sleep, send):
        root.return_value.GetChildren.return_value = [
            Mock(ControlTypeName="WindowControl", NativeWindowHandle=123, ProcessId=321)
        ]
        process.return_value.exe.return_value = "C:\\chrome.exe"
        self.assertTrue(windows.new_chrome_tab("C:\\chrome.exe", self.stop))
        keys = send.call_args.args[0]
        self.assertEqual([(key.ki.wVk, key.ki.dwFlags) for key in keys],
                         [(0x11, 0), (0x54, 0), (0x54, 2), (0x11, 2)])

    @patch("jarvis.windows.subprocess.Popen")
    @patch("jarvis.windows.os.path.isfile", return_value=True)
    def test_website_is_opened_in_chrome_without_a_shell(self, isfile, popen):
        self.assertTrue(windows.open_website("C:\\chrome.exe", "disneyplus.com", self.stop))
        popen.assert_called_once_with(["C:\\chrome.exe", "https://disneyplus.com"], close_fds=True)
        for host in ("example.com/path", "example.com:8080", "127.0.0.1", "example.com;notepad"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                windows.open_website("C:\\chrome.exe", host, self.stop)
        self.stop.set()
        self.assertFalse(windows.open_website("C:\\chrome.exe", "example.com", self.stop))
        popen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
