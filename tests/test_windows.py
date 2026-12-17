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
            windows.dictate(self.target, "hello", self.stop)
        send.assert_not_called()

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.user32.IsWindow", return_value=True)
    @patch("jarvis.windows.focused_target")
    def test_stopped_dictation_never_sends_input(self, focused, is_window, send):
        focused.return_value = self.target
        self.stop.set()
        self.assertFalse(windows.dictate(self.target, "hello", self.stop))
        send.assert_not_called()

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.user32.IsWindow", return_value=True)
    @patch("jarvis.windows.focused_target")
    def test_dictation_produces_unicode_key_pairs(self, focused, is_window, send):
        focused.return_value = self.target
        self.assertTrue(windows.dictate(self.target, "A", self.stop))
        inputs = send.call_args.args[0]
        self.assertEqual([(i.ki.wScan, i.ki.dwFlags) for i in inputs],
                         [(ord("A"), 4), (ord("A"), 6)])

    @patch("jarvis.windows.auto.GetFocusedControl")
    @patch("jarvis.windows.user32.GetForegroundWindow", return_value=123)
    def test_password_and_unlabeled_fields_are_allowed_but_readonly_is_not(self, foreground, focused):
        control = Mock(ControlTypeName="EditControl", IsPassword=True, IsEnabled=True, Name="")
        focused.return_value = control
        control.GetRuntimeId.return_value = [1, 2]
        control.GetPattern.return_value.IsReadOnly = False
        self.assertEqual(windows.focused_target(), windows.Target(123, (1, 2), "selected field", True))
        control.IsPassword = False
        self.assertEqual(windows.focused_target(), windows.Target(123, (1, 2), "selected field"))
        control.GetPattern.return_value.IsReadOnly = True
        with self.assertRaisesRegex(RuntimeError, "editable"):
            windows.focused_target()

    @patch("jarvis.windows.auto.GetFocusedControl")
    @patch("jarvis.windows.user32.GetForegroundWindow", return_value=123)
    def test_any_accessible_editable_control_is_accepted(self, foreground, focused):
        control = Mock(ControlTypeName="ComboBoxControl", IsPassword=False, IsEnabled=True, Name="Search")
        control.GetPattern.return_value.IsReadOnly = False
        control.GetRuntimeId.return_value = [1, 2]
        focused.return_value = control
        self.assertEqual(windows.focused_target(), windows.Target(123, (1, 2), "Search"))
        control.IsEnabled = False
        with self.assertRaisesRegex(RuntimeError, "editable"):
            windows.focused_target()

    @patch("jarvis.windows.auto.GetFocusedControl")
    @patch("jarvis.windows.user32.GetForegroundWindow", return_value=123)
    def test_text_pattern_without_value_pattern_must_confirm_writable(self, foreground, focused):
        control = Mock(IsPassword=False, IsEnabled=True, Name="Editor")
        control.GetRuntimeId.return_value = [1, 2]
        text_pattern = Mock()
        text_pattern.DocumentRange.GetAttributeValue.return_value = False
        control.GetPattern.side_effect = lambda pattern: (
            text_pattern if pattern == windows.auto.PatternId.TextPattern else None)
        focused.return_value = control
        self.assertEqual(windows.focused_target(), windows.Target(123, (1, 2), "Editor"))
        for value in (True, None):
            text_pattern.DocumentRange.GetAttributeValue.return_value = value
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "editable"):
                windows.focused_target()

    @patch("jarvis.windows._send")
    @patch("jarvis.windows.user32.IsWindow", return_value=True)
    @patch("jarvis.windows.focused_target")
    def test_password_state_changes_prevent_typing(self, focused, is_window, send):
        focused.return_value = windows.Target(123, (1, 2), "Message", True)
        with self.assertRaisesRegex(RuntimeError, "changed"):
            windows.dictate(self.target, "hello", self.stop)
        send.assert_not_called()

    @patch("jarvis.windows.comtypes.client.CreateObject")
    def test_installed_apps_match_exact_names_and_reject_ambiguity(self, create):
        first = Mock(Name="Sample App", Path="sample!app")
        second = Mock(Name="Sample App", Path="another!app")
        items = create.return_value.NameSpace.return_value.Items.return_value
        items.Count = 1
        items.Item.return_value = first
        self.assertIs(windows.find_installed_app("sample app"), first)
        windows.launch_installed_app(first)
        first.InvokeVerb.assert_called_once_with("open")
        self.assertIsNone(windows.find_installed_app("unrelated"))
        items.Count = 2
        items.Item.side_effect = [first, second]
        with self.assertRaisesRegex(RuntimeError, "More than one"):
            windows.find_installed_app("sample app")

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
