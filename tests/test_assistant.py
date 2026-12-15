import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis.app import Assistant, HistoryError
from jarvis.browser import BrowserPage, PageMatch
from jarvis.intent import Intent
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

    @patch("jarvis.app.dictate")
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.app.focused_target")
    def test_dictation_requires_confirmation(self, focused, interpret, dictate):
        focused.return_value = self.target
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "type hello", "cancel"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        dictate.assert_not_called()
        self.assertIn("Cancelled.", self.spoken)

    @patch("jarvis.app.dictate", return_value=True)
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.app.focused_target")
    def test_confirmed_dictation_uses_original_target(self, focused, interpret, dictate):
        focused.return_value = self.target
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "type hello", "confirm"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        dictate.assert_called_once_with(self.target, "hello", self.assistant.stop_event,
                                        self.config["dictation_fields"], self.config["apps"])
        phases = []
        while not self.assistant.events.empty():
            kind, value = self.assistant.events.get_nowait()
            if kind == "phase":
                phases.append(value)
        self.assertEqual(phases[:4], ["idle", "command", "processing", "confirmation"])

    @patch("jarvis.app.interpret")
    def test_voice_stop_does_not_invoke_model(self, interpret):
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "stop listening"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        self.assertTrue(self.assistant.stop_event.is_set())
        interpret.assert_not_called()

    @patch("jarvis.app.invoke_match", return_value=True)
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_page_link_is_immediate_but_button_requires_confirmation(self, focused, find, invoke):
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
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "click movie", "cancel"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append,
                                   page_snapshot=(page, ""))
        invoke.assert_not_called()
        self.assertIn("Cancelled.", self.spoken)

    @patch("jarvis.app.invoke_match", return_value=True)
    @patch("jarvis.app.find_matches")
    @patch("jarvis.app.focused_target", return_value=None)
    def test_ambiguous_page_selection_then_confirmation(self, focused, find, invoke):
        page = BrowserPage(10, 20, (30,))
        items = [PageMatch((1,), "Movie", "HyperlinkControl"),
                 PageMatch((2,), "Movie", "ButtonControl")]
        find.return_value = items
        speech = FakeSpeech(self.assistant.stop_event,
                            ["hey jarvis", "click movie", "second", "confirm"])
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
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[0].endswith("Jarvis: Yes?"))
        self.assertTrue(lines[1].endswith("You: first request"))
        self.assertTrue(lines[2].endswith("Jarvis: That action is not supported."))
        self.assertTrue(lines[4].endswith("You: second request"))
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
        self.assertIn("Cancelled.", self.spoken)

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
        self.assertIn("Cancelled.", self.spoken)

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
