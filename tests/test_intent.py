import unittest

from jarvis.intent import (Intent, describe_suggestion, interpret, page_request, parse_intent,
                           verify_transcript, website_request)


class IntentTests(unittest.TestCase):
    def test_bare_click_is_a_verified_gaze_command(self):
        self.assertEqual(interpret("please click", {}, "unused", 1), Intent("gaze_click"))
        verify_transcript(Intent("gaze_click"), "click")
        with self.assertRaises(ValueError):
            verify_transcript(Intent("gaze_click"), "do not click")

    def test_right_click_and_open_link_in_new_tab(self):
        for text, expected in (("right click", Intent("gaze_right_click")),
                               ("right click this button", Intent("gaze_right_click")),
                               ("right-click Settings", Intent("page_right_click", text="settings")),
                               ("open Library in a new tab", Intent("page_new_tab", text="library")),
                               ("click Library in a new tab", Intent("page_new_tab", text="library"))):
            with self.subTest(text=text):
                self.assertEqual(interpret(text, {}, "unused", 1), expected)
                verify_transcript(expected, text)
        with self.assertRaises(ValueError):
            verify_transcript(Intent("page_new_tab", text="other"), "open library in a new tab")

    def test_page_requests_preserve_app_and_website_commands(self):
        self.assertEqual(page_request("click on Avengers that's already on my screen", {"chrome"}),
                         "avengers")
        self.assertEqual(interpret("open Avengers", {"chrome"}, "unused", 1),
                         Intent("page_click", text="avengers"))
        self.assertIsNone(page_request("open chrome", {"chrome"}))
        self.assertIsNone(page_request("open chrome and a new tab", {"chrome"}))
        self.assertEqual(interpret("open example.com", {"chrome"}, "unused", 1),
                         Intent("navigate", text="example.com"))
        verify_transcript(Intent("page_click", text="avengers"), "click on Avengers")
        with self.assertRaises(ValueError):
            verify_transcript(Intent("page_click", text="different"), "click on Avengers")

    def test_spoken_website_is_derived_from_the_transcript(self):
        self.assertEqual(website_request("go to disney plus dot com"), ("disneyplus.com", True))
        self.assertEqual(website_request("visit wikipedia.org"), ("wikipedia.org", False))
        intent = interpret("go to disney plus dot com", {"chrome"}, "unused", 1)
        self.assertEqual(intent, Intent("navigate", text="disneyplus.com"))
        verify_transcript(intent, "go to disney plus dot com")
        with self.assertRaises(ValueError):
            verify_transcript(Intent("navigate", text="different.com"), "go to disney plus dot com")

    def test_invalid_or_multiple_website_instructions_are_rejected(self):
        for request in ("go to disneyplus dot com then delete files",
                        "go to https://example.com", "go to example dot com slash account",
                        "go to 127.0.0.1", "open example.com:8080"):
            with self.subTest(request=request), self.assertRaises(ValueError):
                website_request(request)
        self.assertIsNone(website_request("open chrome and a new tab"))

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

    def test_dictation_is_parsed_verbatim_without_confirmation_words_or_model(self):
        intent = interpret("type in do not stop", {}, "unused", 1)
        self.assertEqual(intent, Intent("dictate", text="do not stop"))
        verify_transcript(intent, "type in do not stop")
        with self.assertRaises(ValueError):
            verify_transcript(Intent("dictate", text="stop"), "type in do not stop")

    def test_suggested_actions_are_bounded_by_original_transcript(self):
        self.assertEqual(describe_suggestion(Intent("gaze_click"), "glick"),
                         "click the control you are looking at")
        self.assertEqual(describe_suggestion(Intent("page_click", text="settings"), "cluck settings"),
                         "click settings")
        self.assertEqual(describe_suggestion(Intent("new_tab"), "new tap"), "open a new tab")
        for intent, transcript in (
            (Intent("gaze_click"), "do not glick"),
            (Intent("gaze_click"), "type glick"),
            (Intent("gaze_click"), "glick example dot com"),
            (Intent("dictate", text="hello"), "tape hello"),
            (Intent("page_click", text="purchase"), "cluck settings"),
            (Intent("launch", app="chrome"), "start firefox"),
        ):
            with self.subTest(intent=intent, transcript=transcript), self.assertRaises(ValueError):
                describe_suggestion(intent, transcript)

    def test_model_can_propose_click_actions_but_not_extra_fields(self):
        self.assertEqual(parse_intent({"action": "gaze_click"}, {}), Intent("gaze_click"))
        self.assertEqual(parse_intent({"action": "page_click", "text": "settings"}, {}),
                         Intent("page_click", text="settings"))
        with self.assertRaises(ValueError):
            parse_intent({"action": "gaze_click", "text": "settings"}, {})


if __name__ == "__main__":
    unittest.main()
