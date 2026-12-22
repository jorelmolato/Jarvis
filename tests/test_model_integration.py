import os
import threading
import unittest

from jarvis.app import ROOT, load_config
from jarvis.intent import describe_suggestion, interpret, suggest_intent, verify_transcript
from jarvis.server import LocalServer


@unittest.skipUnless(os.environ.get("JARVIS_TEST_MODEL") == "1", "Set JARVIS_TEST_MODEL=1 to test local inference")
class LocalModelTests(unittest.TestCase):
    def test_supported_and_unsupported_commands(self):
        config, _ = load_config()
        apps = dict(config["apps"], **{"my game": "C:\\Games\\game.exe"})
        cases = [
            ("open chrome", "launch", "chrome"),
            ("start my game", "launch", "my game"),
            ("open a new tab", "new_tab", ""),
            ("open chrome and a new tab", "open_chrome_tab", ""),
            ("type good morning", "dictate", "good morning"),
            ("delete my files", "unsupported", ""),
        ]
        with LocalServer(ROOT, config["ollama_model"], threading.Event()) as server:
            for transcript, action, value in cases:
                with self.subTest(transcript=transcript):
                    intent = interpret(transcript, apps, config["ollama_model"], server.port)
                    verify_transcript(intent, transcript)
                    self.assertEqual(intent.action, action)
                    if action == "launch":
                        self.assertEqual(intent.app, value)
                    elif action == "dictate":
                        self.assertEqual(intent.text.lower(), value)

    def test_recovers_misheard_actions_without_changing_targets(self):
        with LocalServer(ROOT, "qwen2.5:3b", threading.Event()) as server:
            for transcript, expected in (("glick", "click the control you are looking at"),
                                         ("cluck settings", "click settings"),
                                         ("new tap", "open a new tab")):
                with self.subTest(transcript=transcript):
                    intent = suggest_intent(transcript, {"chrome"}, "qwen2.5:3b", server.port)
                    self.assertEqual(describe_suggestion(intent, transcript), expected)


if __name__ == "__main__":
    unittest.main()
