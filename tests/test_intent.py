import unittest

from jarvis.intent import Intent, parse_intent, verify_transcript


class IntentTests(unittest.TestCase):
    def test_only_configured_apps_are_accepted(self):
        self.assertEqual(parse_intent({"action": "launch", "app": "chrome"}, {"chrome"}),
                         Intent("launch", app="chrome"))
        with self.assertRaises(ValueError):
            parse_intent({"action": "launch", "app": "powershell"}, {"chrome"})

    def test_rejects_extra_fields_and_invalid_actions(self):
        for value in ({"action": "launch", "app": "chrome", "command": "x"},
                      {"action": "dictate", "text": ""},
                      {"action": "dictate", "text": "a" * 501},
                      {"action": "run", "text": "anything"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_intent(value, {"chrome"})

    def test_requires_action_target_and_dictation_in_transcript(self):
        verify_transcript(Intent("launch", app="chrome"), "please open chrome")
        verify_transcript(Intent("dictate", text="hello world"), "type hello world")
        verify_transcript(Intent("new_tab"), "open a new tab")
        verify_transcript(parse_intent({"action": "open_chrome_tab"}, {"chrome"}),
                          "open chrome and a new tab")
        for intent, text in ((Intent("launch", app="chrome"), "open firefox"),
                             (Intent("dictate", text="send money"), "type hello"),
                             (Intent("new_tab"), "open a tab"),
                             (Intent("launch", app="chrome"), "do not open chrome"),
                             (Intent("open_chrome_tab"), "open chrome")):
            with self.subTest(intent=intent), self.assertRaises(ValueError):
                verify_transcript(intent, text)


if __name__ == "__main__":
    unittest.main()
