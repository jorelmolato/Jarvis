import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis.app import Assistant, HistoryError
from jarvis.browser import BrowserPage, PageMatch, PageUnavailable
from jarvis.intent import Intent
from jarvis.visual import VisualWindow, VisualMatch
from jarvis.windows import Target


class FakeSpeech:
    def __init__(self, stop, answers):
        self.stop = stop
        self.answers = iter(answers)

    def listen(self, **kwargs):
        try:
            return next(self.answers)
        except StopIteration:
            self.stop.set()
            return ""


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.assistant = Assistant()
        self.assistant.history_path = Path(self.directory.name) / "history.log"
        self.config = {"wake_phrase": "hey jarvis", "ollama_model": "local",
                       "apps": {"chrome": "C:\\chrome.exe"}, "dictation_fields": []}
        self.target = Target(123, (1, 2), "Message")
        self.spoken = []
        patcher = patch("jarvis.app.suggest_intent", return_value=Intent("unsupported"))
        self.suggest = patcher.start()
        self.addCleanup(patcher.stop)

    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    def test_shortcut_bypasses_wake_phrase_and_signals_ready(self, interpret, focused):
        assistant = self.assistant
        assistant.shortcut_event.set()
        calls = []

        class ShortcutSpeech:
            def listen(self, **kwargs):
                calls.append(kwargs)
                if kwargs.get("wake"):
                    if len(calls) == 1:
                        self_assert.assertTrue(kwargs["trigger"].is_set())
                        return None
                    assistant.stop_event.set()
                    return ""
                self_assert.assertFalse(assistant.shortcut_allowed)
                kwargs["on_ready"]()
                self_assert.assertIn(("phase", "command"), list(assistant.events.queue))
                return "do something"

        self_assert = self
        assistant.listen_loop(self.config, ShortcutSpeech(), 1234, lambda _: None, self.spoken.append,
                              shortcut_enabled=True)
        interpret.assert_called_once()
        self.assertEqual(interpret.call_args.args[0], "do something")
        self.assertNotIn("Yes?", self.spoken)
        self.assertIn(("heard", "do something"), list(assistant.events.queue))

    def test_shortcut_requests_are_not_queued_while_busy(self):
        self.assertFalse(self.assistant.request_command())
        self.assistant.shortcut_allowed = True
        self.assertTrue(self.assistant.request_command())
        self.assertFalse(self.assistant.request_command())
        self.assistant.stop()
        self.assertFalse(self.assistant.request_command())

    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    def test_continuous_mode_processes_commands_without_wake_or_timeout_prompts(self, interpret, focused):
        self.assistant.continuous.set()
        assistant = self.assistant

        class ContinuousSpeech:
            def __init__(self):
                self.calls = 0

            def listen(self, **kwargs):
                self.calls += 1
                self_assert.assertFalse(kwargs.get("wake", False))
                if self.calls == 1:
                    return ""
                if self.calls == 2:
                    kwargs["on_processing"]()
                    return "do something"
                assistant.stop_event.set()
                return ""

        self_assert = self
        self.assistant.listen_loop(self.config, ContinuousSpeech(), 1234, lambda _: None, self.spoken.append,
                                   shortcut_enabled=True)
        interpret.assert_called_once()
        self.assertNotIn("Yes?", self.spoken)
        self.assertNotIn("I did not hear a request.", self.spoken)
        self.assertIn(("phase", "processing"), list(assistant.events.queue))

    @patch("jarvis.app.interpret")
    def test_disabling_continuous_mode_discards_inflight_transcript(self, interpret):
        assistant = self.assistant
        assistant.continuous.set()

        class ContinuousSpeech:
            def listen(self, **kwargs):
                if kwargs.get("wake"):
                    assistant.stop_event.set()
                    return ""
                assistant.toggle_continuous()
                return "click something"

        assistant.listen_loop(self.config, ContinuousSpeech(), 1234, lambda _: None, self.spoken.append,
                              shortcut_enabled=True)
        interpret.assert_not_called()

    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    def test_hotkey_interrupts_wake_listening_and_starts_continuous_commands(self, interpret, focused):
        assistant = self.assistant

        class Speech:
            def __init__(self):
                self.calls = 0

            def listen(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    self_assert.assertTrue(kwargs["wake"])
                    assistant.toggle_continuous()
                    return None
                if self.calls == 2:
                    self_assert.assertFalse(kwargs.get("wake", False))
                    return "do something"
                assistant.stop_event.set()
                return ""

        self_assert = self
        assistant.listen_loop(self.config, Speech(), 1234, lambda _: None, self.spoken.append,
                              shortcut_enabled=True)
        interpret.assert_called_once()
        self.assertNotIn("Yes?", self.spoken)

    @patch("jarvis.app.dictate", return_value=True)
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="where are you"))
    @patch("jarvis.app.focused_target")
    def test_shortcut_captures_focused_field_before_transcription(self, focused, interpret, dictate):
        focused.side_effect = [self.target, RuntimeError("Focus changed")]
        self.assistant.shortcut_event.set()
        assistant = self.assistant

        class ShortcutSpeech:
            def __init__(self):
                self.count = 0

            def listen(self, **kwargs):
                self.count += 1
                if self.count == 1:
                    return None
                if self.count == 2:
                    self_assert.assertEqual(focused.call_count, 1)
                    kwargs["on_ready"]()
                    return "type in where are you"
                assistant.stop_event.set()
                return ""

        self_assert = self
        self.assistant.listen_loop(self.config, ShortcutSpeech(), 1234, lambda _: None, self.spoken.append,
                                   shortcut_enabled=True)
        dictate.assert_called_once_with(self.target, "where are you", self.assistant.stop_event)
        self.assertEqual(focused.call_count, 1)

    @patch("jarvis.app.dictate", return_value=True)
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.app.focused_target")
    def test_shortcut_can_use_field_selected_while_listening(self, focused, interpret, dictate):
        focused.side_effect = [RuntimeError("Select an accessible text field first."), self.target]
        self.assistant.shortcut_event.set()
        assistant = self.assistant

        class ShortcutSpeech:
            def __init__(self):
                self.count = 0

            def listen(self, **kwargs):
                self.count += 1
                if self.count == 1:
                    return None
                if self.count == 2:
                    kwargs["on_ready"]()
                    return "type hello"
                assistant.stop_event.set()
                return ""

        self.assistant.listen_loop(self.config, ShortcutSpeech(), 1234, lambda _: None, self.spoken.append,
                                   shortcut_enabled=True)
        self.assertEqual(focused.call_count, 2)
        dictate.assert_called_once()

    @patch("jarvis.app.dictate", return_value=True)
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.app.focused_target")
    def test_dictation_types_without_confirmation(self, focused, interpret, dictate):
        focused.return_value = self.target
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "type hello"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        dictate.assert_called_once_with(self.target, "hello", self.assistant.stop_event)
        self.assertNotIn("Text input sent.", self.spoken)

    @patch("jarvis.app.dictate", return_value=True)
    @patch("jarvis.app.focused_target")
    def test_password_dictation_is_not_logged_or_displayed(self, focused, dictate):
        focused.return_value = Target(123, (1, 2), "selected field", True)
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "type private secret"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        self.assertEqual(dictate.call_args.args[1], "private secret")
        self.assertNotIn("private secret", self.assistant.history_path.read_text(encoding="utf-8"))
        self.assertNotIn("private secret", repr(list(self.assistant.events.queue)))
        self.assertNotIn("private secret", repr(self.spoken))

    @patch("jarvis.app.launch_installed_app")
    @patch("jarvis.app.find_installed_app")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_voice_launches_an_installed_app(self, focused, find, launch_app):
        item = object()
        find.return_value = item
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "open sample app"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        find.assert_called_once_with("sample app")
        launch_app.assert_called_once_with(item)

    @patch("jarvis.app.interpret")
    def test_voice_stop_does_not_invoke_model(self, interpret):
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "stop listening"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        self.assertTrue(self.assistant.stop_event.is_set())
        interpret.assert_not_called()

    @patch("jarvis.app.invoke_match", return_value=True)
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_page_link_and_button_are_immediate(self, focused, find, invoke):
        page = BrowserPage(10, 20, (30,))
        link = PageMatch((1,), "Movie", "HyperlinkControl")
        button = PageMatch((2,), "Movie", "ButtonControl")
        find.return_value = [link]
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click movie"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                   page_snapshot=(page, ""))
        invoke.assert_called_once_with(page, "C:\\chrome.exe", None, link, self.assistant.stop_event)
        invoke.reset_mock()
        self.assistant.stop_event.clear()
        find.return_value = [button]
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click movie"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                   page_snapshot=(page, ""))
        invoke.assert_called_once_with(page, "C:\\chrome.exe", None, button, self.assistant.stop_event)
        self.assertEqual(self.spoken, [])

    @patch("jarvis.app.invoke_match", return_value=True)
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_right_click_and_open_link_in_new_tab(self, focused, find, invoke):
        page = BrowserPage(10, 20, (30,))
        link = PageMatch((1,), "Library", "HyperlinkControl")
        find.return_value = [link]
        for request, button in (("right click library", "right"),
                                ("open library in a new tab", "middle")):
            with self.subTest(request=request):
                self.assistant.stop_event.clear()
                invoke.reset_mock()
                speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", request])
                self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                           page_snapshot=(page, ""))
                invoke.assert_called_once_with(page, "C:\\chrome.exe", None, link,
                                               self.assistant.stop_event, button=button)
        self.assertEqual(self.spoken, [])
        find.return_value = [PageMatch((2,), "Library", "ButtonControl")]
        self.assistant.stop_event.clear()
        invoke.reset_mock()
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "open library in a new tab"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                   page_snapshot=(page, ""))
        invoke.assert_not_called()
        self.assertIn("No matching link can be opened in a new tab.", self.spoken)

    @patch("jarvis.app.invoke_gaze_target", return_value=True)
    @patch("jarvis.app.find_gaze_target")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_right_click_this_button_uses_gaze(self, focused, find, invoke):
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        selected = VisualMatch("Library", (10, 10, 100, 30))
        find.return_value = [selected]
        self.assistant.gaze = unittest.mock.Mock()
        self.assistant.gaze.is_current.return_value = True
        self.assistant.gaze_snapshot = (page, (50, 20), 1, "")
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "right click this button"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_called_once_with(page, selected, self.assistant.stop_event, button="right")
        self.assertEqual(self.spoken, [])

    @patch("jarvis.app.invoke_gaze_target", return_value=True)
    @patch("jarvis.app.find_gaze_target")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_gaze_click_uses_snapshot_without_confirmation(self, focused, find, invoke):
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        selected = VisualMatch("Library", (10, 10, 100, 30))
        find.return_value = [selected]
        self.assistant.gaze = unittest.mock.Mock()
        self.assistant.gaze.is_current.return_value = True
        self.assistant.gaze_snapshot = (page, (50, 20), 1, "")
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        find.assert_called_with(page, (50, 20), self.assistant.stop_event)
        invoke.assert_called_once_with(page, selected, self.assistant.stop_event)
        invoke.reset_mock()
        self.assistant.stop_event.clear()
        self.assistant.gaze.is_current.return_value = False
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_not_called()
        self.assertIn("Eye tracking was stopped; nothing was clicked.", self.spoken)

    @patch("jarvis.app.invoke_gaze_target", return_value=True)
    @patch("jarvis.app.find_gaze_target")
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    @patch("jarvis.app.focused_target", return_value=None)
    def test_misheard_click_requires_command_confirmation(self, focused, interpret, find, invoke):
        self.suggest.return_value = Intent("gaze_click")
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        selected = VisualMatch("Library", (10, 10, 100, 30))
        find.return_value = [selected]
        self.assistant.gaze = unittest.mock.Mock()
        self.assistant.gaze.is_current.return_value = True
        self.assistant.gaze_snapshot = (page, (50, 20), 1, "")
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "glick", "cancel"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_not_called()
        self.assistant.stop_event.clear()
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "glick", "confirm"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_called_once_with(page, selected, self.assistant.stop_event)
        self.assertIn("Did you mean click the control you are looking at? Say confirm or cancel.", self.spoken)

    @patch("jarvis.app.invoke_gaze_target", return_value=True)
    @patch("jarvis.app.find_gaze_target")
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    @patch("jarvis.app.focused_target", return_value=None)
    def test_suggestion_confirmation_does_not_replace_command_gaze(self, focused, interpret, find, invoke):
        self.suggest.return_value = Intent("gaze_click")
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        selected = VisualMatch("Library", (10, 10, 100, 30))
        find.return_value = [selected]
        self.assistant.gaze = unittest.mock.Mock()
        self.assistant.gaze.is_current.return_value = True
        self.assistant.gaze_snapshot = (page, (50, 20), 1, "")
        assistant = self.assistant

        class ChangingGazeSpeech(FakeSpeech):
            def listen(self, **kwargs):
                answer = super().listen(**kwargs)
                if answer == "confirm":
                    assistant.gaze_snapshot = (page, (300, 300), 1, "")
                return answer

        speech = ChangingGazeSpeech(self.assistant.stop_event,
                                    ["hey jarvis", "glick", "confirm", "confirm"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        find.assert_called_once_with(page, (50, 20), self.assistant.stop_event)
        invoke.assert_called_once()

    @patch("jarvis.app.interpret", return_value=Intent("gaze_click"))
    @patch("jarvis.app.focused_target", return_value=None)
    def test_speech_correction_does_not_apply_to_text_commands(self, focused, interpret):
        speech = FakeSpeech(self.assistant.stop_event, ["text", "glick"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                   speech_correction=False)
        self.assertIn("The gaze click was not clearly specified.", self.spoken)
        self.assertFalse(any(message.startswith("Did you mean") for message in self.spoken))

    @patch("jarvis.app.invoke_gaze_target", return_value=True)
    @patch("jarvis.app.find_gaze_target")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_gaze_choice_requires_valid_choice(self, focused, find, invoke):
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        first = VisualMatch("First", (10, 10, 50, 30))
        second = VisualMatch("Second", (10, 40, 50, 60))
        find.return_value = [first, second]
        self.assistant.gaze = unittest.mock.Mock()
        self.assistant.gaze.is_current.return_value = True
        self.assistant.gaze_snapshot = (page, (50, 20), 1, "")
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click", "two"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_called_once_with(page, second, self.assistant.stop_event)
        self.assertTrue(any("Choose a gaze target" in message for message in self.spoken))
        invoke.reset_mock()
        self.assistant.stop_event.clear()
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click", "cancel"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_not_called()

    @patch("jarvis.app.invoke_visual_match", return_value=True)
    @patch("jarvis.app.find_visual_matches")
    @patch("jarvis.app.capture_visual")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_application_visual_click_has_no_confirmation(self, focused, capture, find, invoke):
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\example.exe")
        match = VisualMatch("LIBRARY", (10, 10, 100, 30))
        capture.return_value = page
        find.return_value = [match]
        self.config["apps"] = {}
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click library"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_called_once_with(page, match, self.assistant.stop_event)

    @patch("jarvis.app.invoke_visual_match", return_value=True)
    @patch("jarvis.app.find_visual_matches")
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.capture_page")
    @patch("jarvis.app.capture_visual")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_chrome_uses_visual_fallback_only_when_page_has_no_match(
        self, focused, capture, capture_page, find_page, find_visual, invoke_visual
    ):
        visual_page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\chrome.exe")
        page = BrowserPage(10, 20, (30,))
        capture.return_value = visual_page
        capture_page.return_value = page
        find_page.return_value = []
        match = VisualMatch("Library", (10, 10, 100, 30))
        find_visual.return_value = [match]
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click library", "confirm"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        find_page.assert_called_once()
        invoke_visual.assert_called_once_with(visual_page, match, self.assistant.stop_event)

    @patch("jarvis.app.invoke_visual_match", return_value=True)
    @patch("jarvis.app.find_visual_matches")
    @patch("jarvis.app.capture_page", side_effect=PageUnavailable("No page"))
    @patch("jarvis.app.capture_visual")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_chrome_without_accessible_page_can_use_visual_click(
        self, focused, capture, capture_page, find_visual, invoke_visual
    ):
        page = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\chrome.exe")
        capture.return_value = page
        match = VisualMatch("Library", (10, 10, 100, 30))
        find_visual.return_value = [match]
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click library", "confirm"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke_visual.assert_called_once_with(page, match, self.assistant.stop_event)

    @patch("jarvis.app.find_visual_matches")
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.capture_page")
    @patch("jarvis.app.capture_visual")
    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.invoke_match", return_value=True)
    def test_chrome_page_match_keeps_existing_accessible_behavior(
        self, invoke, focused, capture, capture_page, find_page, find_visual
    ):
        page = BrowserPage(10, 20, (30,))
        capture.return_value = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\chrome.exe")
        capture_page.return_value = page
        link = PageMatch((1,), "Library", "HyperlinkControl")
        find_page.return_value = [link]
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click library"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        invoke.assert_called_once()
        find_visual.assert_not_called()

    @patch("jarvis.app.find_visual_matches")
    @patch("jarvis.app.find_matches", side_effect=PageUnavailable("Page changed"))
    @patch("jarvis.app.capture_page", return_value=BrowserPage(10, 20, (30,)))
    @patch("jarvis.app.capture_visual")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_chrome_page_failure_after_capture_does_not_fall_back(
        self, focused, capture, capture_page, find_page, find_visual
    ):
        capture.return_value = VisualWindow(10, 20, (0, 0, 500, 500), "C:\\chrome.exe")
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click library"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        find_visual.assert_not_called()
        self.assertIn("Page changed", self.spoken)

    @patch("jarvis.app.invoke_match", return_value=True)
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_ambiguous_page_selection_then_confirmation(self, focused, find, invoke):
        page = BrowserPage(10, 20, (30,))
        items = [PageMatch((1,), "Movie", "HyperlinkControl"),
                 PageMatch((2,), "Movie", "ButtonControl")]
        find.return_value = items
        speech = FakeSpeech(self.assistant.stop_event,
                            ["hey jarvis", "click movie", "second"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                   page_snapshot=(page, ""), panel_window=11)
        invoke.assert_called_once_with(page, "C:\\chrome.exe", 11, items[1], self.assistant.stop_event)
        self.assertTrue(any("ordered top to bottom" in message for message in self.spoken))

    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    def test_history_appends_requests_and_responses_across_sessions(self, interpret, focused):
        for request in ("first request", "second request"):
            self.assistant.stop_event.clear()
            speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", request])
            self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        lines = self.assistant.history_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[0].endswith("You: first request"))
        self.assertTrue(lines[1].endswith("Jarvis: That action is not supported."))
        self.assertTrue(lines[2].endswith("You: second request"))
        self.assertTrue(all(line.startswith("[") and "] " in line for line in lines))
        self.assertNotIn("hey jarvis", "\n".join(lines))

    def test_history_write_failure_stops_processing(self):
        self.assistant.history_path = Path(self.directory.name)
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "open chrome"])
        with patch("jarvis.app.interpret") as interpret, self.assertRaises(HistoryError):
            self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        interpret.assert_not_called()

    @patch("jarvis.app.open_website", return_value=True)
    @patch("jarvis.app.focused_target", return_value=None)
    def test_ambiguous_spoken_domain_requires_confirmation(self, focused, open_website):
        speech = FakeSpeech(self.assistant.stop_event,
                            ["hey jarvis", "go to disney plus dot com", "cancel"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        open_website.assert_not_called()
        self.assertNotIn("Cancelled.", self.spoken)

    @patch("jarvis.app.open_website", return_value=True)
    @patch("jarvis.app.focused_target", return_value=None)
    def test_confirmed_website_opens_in_configured_chrome(self, focused, open_website):
        speech = FakeSpeech(self.assistant.stop_event,
                            ["hey jarvis", "go to disney plus dot com", "confirm"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        open_website.assert_called_once_with("C:\\chrome.exe", "disneyplus.com", self.assistant.stop_event)
        self.assertIn(("heard", "go to disney plus dot com"), list(self.assistant.events.queue))

    @patch("jarvis.app.open_website", return_value=True)
    @patch("jarvis.app.focused_target", return_value=None)
    def test_misheard_website_request_can_be_repeated_and_confirmed(self, focused, open_website):
        speech = FakeSpeech(self.assistant.stop_event,
                            ["hey jarvis", "with to disney plus dot com",
                             "disney plus dot com", "confirm"])
        with patch("jarvis.app.interpret", return_value=Intent("dictate", text="disney plus dot com")):
            self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        open_website.assert_called_once_with("C:\\chrome.exe", "disneyplus.com", self.assistant.stop_event)
        self.assertIn(("heard", "disney plus dot com"), list(self.assistant.events.queue))
        self.assertTrue(any("Say only the domain" in message for message in self.spoken))

    @patch("jarvis.app.open_website", return_value=True)
    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    def test_recovered_website_requires_confirmation_even_for_one_word_domain(
        self, interpret, focused, open_website
    ):
        speech = FakeSpeech(self.assistant.stop_event,
                            ["hey jarvis", "with to example dot com", "example dot com", "cancel"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        open_website.assert_not_called()
        self.assertNotIn("Cancelled.", self.spoken)

    @patch("jarvis.app.open_website")
    @patch("jarvis.app.focused_target", return_value=None)
    @patch("jarvis.app.interpret", return_value=Intent("unsupported"))
    def test_recovery_rejects_negated_and_invalid_domain_responses(self, interpret, focused, open_website):
        for answer in ("do not open example dot com", "example dot com slash account", "cancel"):
            with self.subTest(answer=answer):
                self.assistant.stop_event.clear()
                speech = FakeSpeech(self.assistant.stop_event,
                                    ["hey jarvis", "with to example dot com", answer])
                self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
                open_website.assert_not_called()

    @patch("jarvis.app.launch")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_stop_cancels_pending_model_action(self, focused, launch):
        started = threading.Event()
        release = threading.Event()

        def delayed_model(*args):
            started.set()
            release.wait(5)
            return Intent("launch", app="chrome")

        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "open chrome"])
        with patch("jarvis.app.interpret", side_effect=delayed_model):
            worker = threading.Thread(target=self.assistant.listen_loop,
                                      args=(self.config, speech, 1234, lambda _: None, self.spoken.append))
            worker.start()
            try:
                self.assertTrue(started.wait(2))
                self.assistant.stop_event.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                launch.assert_not_called()
            finally:
                release.set()
                worker.join(5)


if __name__ == "__main__":
    unittest.main()
