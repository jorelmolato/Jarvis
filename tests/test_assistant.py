import threading
import unittest
from unittest.mock import patch

from jarvis.app import Assistant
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
        self.assistant = object.__new__(Assistant)
        self.assistant.stop_event = threading.Event()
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

    @patch("jarvis.app.interpret")
    def test_voice_stop_does_not_invoke_model(self, interpret):
        speech = FakeSpeech(self.assistant.stop_event, ["hey jarvis", "stop listening"])
        self.assistant.listen_loop(self.config, speech, 1234, lambda _: None, self.spoken.append)
        self.assertTrue(self.assistant.stop_event.is_set())
        interpret.assert_not_called()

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
