import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis.browser import BrowserPage, PageMatch
from jarvis.intent import Intent
from jarvis.text_commands import TextCommands
from jarvis.windows import Target


class FakeServer:
    def __init__(self, *args):
        self.port = 1234

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class TextCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.commands = TextCommands()
        self.commands.assistant.history_path = Path(self.tmp.name) / "history.log"
        self.config = {"wake_phrase": "hey jarvis", "ollama_model": "local",
                       "apps": {"chrome": "C:\\chrome.exe"}, "dictation_fields": []}

    def wait_for(self, kind):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            event = self.commands.events.get(timeout=2)
            if event[0] == kind:
                return event
        self.fail(f"No {kind} event")

    @patch("jarvis.app.invoke_match", return_value=True)
    @patch("jarvis.app.find_matches")
    @patch("jarvis.text_commands.LocalServer", FakeServer)
    def test_typed_page_selection_and_button_confirmation(self, find, invoke):
        page = BrowserPage(10, 20, (30,))
        items = [PageMatch((1,), "Movie", "HyperlinkControl"),
                 PageMatch((2,), "Movie", "ButtonControl")]
        find.return_value = items
        self.commands.start(self.config, "click movie", (None, "no target"), (page, ""), 11)
        self.wait_for("text_prompt")
        invoke.assert_not_called()
        self.commands.answer("2")
        self.wait_for("text_prompt")
        invoke.assert_not_called()
        self.commands.answer("confirm")
        self.wait_for("text_done")
        self.commands.worker.join()
        invoke.assert_called_once_with(page, "C:\\chrome.exe", 11, items[1],
                                       self.commands.assistant.stop_event)

    @patch("jarvis.app.open_website", return_value=True)
    @patch("jarvis.text_commands.LocalServer", FakeServer)
    def test_typed_website_uses_existing_dispatch_without_microphone(self, open_website):
        self.commands.start(self.config, "visit example.com", (None, "no target"))
        self.wait_for("text_done")
        self.commands.worker.join()
        open_website.assert_called_once_with("C:\\chrome.exe", "example.com",
                                              self.commands.assistant.stop_event)
        self.assertIn("You: visit example.com",
                      self.commands.assistant.history_path.read_text(encoding="utf-8"))

    @patch("jarvis.app.dictate", return_value=True)
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.text_commands.LocalServer", FakeServer)
    def test_dictation_waits_for_confirmation_and_refocus(self, interpret, dictate):
        target = Target(123, (1, 2), "Message")
        self.commands.start(self.config, "type hello", (target, ""))
        self.wait_for("text_prompt")
        dictate.assert_not_called()
        self.commands.answer("confirm")
        self.wait_for("text_refocus")
        dictate.assert_not_called()
        self.commands.refocus_event.set()
        self.wait_for("text_done")
        self.commands.worker.join()
        dictate.assert_called_once_with(target, "hello", self.commands.assistant.stop_event,
                                         self.config["dictation_fields"], self.config["apps"])

    @patch("jarvis.app.dictate")
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.text_commands.LocalServer", FakeServer)
    def test_cancelling_pending_refocus_never_dictates(self, interpret, dictate):
        self.commands.start(self.config, "type hello", (Target(123, (1, 2), "Message"), ""))
        self.wait_for("text_prompt")
        self.commands.answer("confirm")
        self.wait_for("text_refocus")
        self.commands.stop()
        self.wait_for("text_done")
        self.commands.worker.join()
        dictate.assert_not_called()

    @patch("jarvis.app.dictate")
    @patch("jarvis.app.interpret", return_value=Intent("dictate", text="hello"))
    @patch("jarvis.text_commands.LocalServer", FakeServer)
    def test_unapproved_snapshot_does_not_prompt_or_dictate(self, interpret, dictate):
        self.commands.start(self.config, "type hello", (None, "Select an approved field first."))
        self.wait_for("text_done")
        self.commands.worker.join()
        dictate.assert_not_called()
        self.assertIn("Select an approved field first.",
                      self.commands.assistant.history_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
