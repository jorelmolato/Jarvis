import json
import os
import queue
import re
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import comtypes.client
import uiautomation as auto

from .audio import Speech, resolve_microphone
from .browser import PageUnavailable, capture_page, find_matches, invoke_match
from .hotkeys import DEFAULT_CONTINUOUS_SHORTCUT, DEFAULT_LISTENING_SHORTCUT, parse_listening_shortcut
from .gaze_target import find_gaze_target, invoke_gaze_target
from .intent import (Intent, application_request, describe_suggestion, interpret, normalized, pointer_request,
                     suggest_intent, verify_transcript, website_request)
from .server import LocalServer
from .visual import capture_visual, find_visual_matches, invoke_visual_match
from .voice import DEFAULT_VOICE, VOICES, Voice
from .windows import dictate, find_installed_app, focused_target, launch, launch_installed_app, new_chrome_tab, open_website


ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


class HistoryError(Exception):
    pass


def choice_number(answer):
    numbers = {"one": 1, "first": 1, "two": 2, "second": 2,
               "three": 3, "third": 3, "four": 4, "fourth": 4,
               "five": 5, "fifth": 5, "six": 6, "sixth": 6,
               "seven": 7, "seventh": 7, "eight": 8, "eighth": 8,
               "nine": 9, "ninth": 9, "ten": 10, "tenth": 10}
    answer = re.sub(r"^(?:option|number) ", "", normalized(answer))
    return int(answer) if answer.isascii() and answer.isdigit() else numbers.get(answer, 0)


def validate_config(config):
    if not isinstance(config, dict):
        raise ValueError("The configuration must be a JSON object.")
    wake = config.get("wake_phrase")
    model = config.get("ollama_model")
    speech = config.get("speech_model")
    apps = config.get("apps")
    if not isinstance(wake, str) or not wake.strip():
        raise ValueError("Configure a nonempty wake_phrase.")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Configure a nonempty ollama_model.")
    if not isinstance(speech, str) or not speech.strip():
        raise ValueError("Configure a speech_model path.")
    if not isinstance(apps, dict):
        raise ValueError("Configure apps as an object.")
    for name, executable in apps.items():
        if (not isinstance(name, str) or not name.strip() or name != name.lower()
                or not isinstance(executable, str) or not os.path.isabs(executable)):
            raise ValueError("App names must be lowercase and their executable paths absolute.")
    microphone = config.get("microphone")
    if microphone is not None and (
        not isinstance(microphone, dict) or set(microphone) != {"name", "hostapi"}
        or not all(isinstance(value, str) and value.strip() for value in microphone.values())
    ):
        raise ValueError("Microphone must identify a device name and audio host.")
    if not isinstance(config.get("overlay_enabled", True), bool):
        raise ValueError("Overlay setting must be true or false.")
    if not isinstance(config.get("start_listening", False), bool):
        raise ValueError("Start listening setting must be true or false.")
    listening_key = parse_listening_shortcut(config.get("listening_shortcut", DEFAULT_LISTENING_SHORTCUT))
    continuous_key = parse_listening_shortcut(config.get("continuous_shortcut", DEFAULT_CONTINUOUS_SHORTCUT))
    if listening_key == continuous_key:
        raise ValueError("Listening and continuous listening shortcuts must be different.")
    volume = config.get("voice_volume", 100)
    if isinstance(volume, bool) or not isinstance(volume, int) or not 0 <= volume <= 100:
        raise ValueError("Voice volume must be between 0 and 100.")
    selected_voice = config.get("voice", DEFAULT_VOICE)
    if not isinstance(selected_voice, str) or selected_voice not in VOICES:
        raise ValueError("Choose a supported voice in settings.")
    return config


def load_config(path=None):
    path = path or ROOT / "config.json"
    if not path.exists():
        example = ROOT / "config.example.json"
        if path != ROOT / "config.json" or not example.is_file():
            raise RuntimeError("Copy config.example.json to config.json and configure your apps.")
        with example.open(encoding="utf-8") as file:
            config = json.load(file)
        validate_config(config)
        save_config(config, path)
    with path.open(encoding="utf-8") as file:
        config = json.load(file)
    validate_config(config)
    speech_path = Path(config["speech_model"])
    if not speech_path.is_absolute():
        speech_path = ROOT / speech_path
    if not speech_path.is_dir():
        raise RuntimeError(f"Speech model not found: {speech_path}. See the setup instructions.")
    return config, speech_path


def save_config(config, path=None):
    validate_config(config)
    path = path or ROOT / "config.json"
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".jarvis-", suffix=".tmp", delete=False) as file:
            temp = Path(file.name)
            json.dump(config, file, indent=2, ensure_ascii=False)
            file.write("\n")
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


class Assistant:
    def __init__(self):
        self.stop_event = threading.Event()
        self.events = queue.Queue()
        self.worker = None
        self.history_path = ROOT / "history.log"
        self.shortcut_event = threading.Event()
        self.shortcut_lock = threading.Lock()
        self.shortcut_allowed = False
        self.continuous = threading.Event()
        self.mode_changed = threading.Event()
        self.shortcut_requested = False
        self.gaze = None
        self.gaze_snapshot = None

    def record(self, speaker, message):
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        text = message.replace("\r", "\\r").replace("\n", "\\n")
        try:
            with self.history_path.open("a", encoding="utf-8") as file:
                file.write(f"[{timestamp}] {speaker}: {text}\n")
        except OSError as exc:
            raise HistoryError(f"Cannot write history log {self.history_path}: {exc}") from exc

    def start(self, config, path, *, shortcut=False, continuous=False):
        if self.worker and self.worker.is_alive():
            return False
        validate_config(config)
        self.stop_event.clear()
        with self.shortcut_lock:
            self.shortcut_event.clear()
            self.mode_changed.clear()
            self.shortcut_requested = shortcut
            if continuous:
                self.continuous.set()
            else:
                self.continuous.clear()
            self.shortcut_allowed = True
            if shortcut:
                self.shortcut_event.set()
        self.events.put(("status", "Loading local speech model..."))
        self.worker = threading.Thread(target=self.run, args=(config, path), daemon=True)
        self.worker.start()
        return True

    def stop(self):
        self.stop_event.set()
        with self.shortcut_lock:
            self.shortcut_allowed = False
            self.shortcut_event.clear()
            self.shortcut_requested = False
            self.continuous.clear()
            self.mode_changed.set()
        self.events.put(("phase", "idle"))
        self.events.put(("status", "Stopping; waiting for the current operation..."))

    def phase(self, value):
        self.events.put(("phase", value))

    def request_command(self):
        with self.shortcut_lock:
            if not self.shortcut_allowed or self.shortcut_event.is_set() or self.stop_event.is_set():
                return False
            self.shortcut_event.set()
            self.shortcut_requested = True
            return True

    def toggle_continuous(self):
        with self.shortcut_lock:
            if self.continuous.is_set():
                self.continuous.clear()
            else:
                self.continuous.set()
            self.mode_changed.set()
            self.shortcut_event.set()
            return self.continuous.is_set()

    def run(self, config, path):
        def status(message):
            self.events.put(("status", message))

        try:
            with auto.UIAutomationInitializerInThread():
                status("Loading local voice model...")
                voice = Voice(ROOT, config.get("voice", DEFAULT_VOICE),
                              config.get("voice_volume", 100), self.stop_event)

                def speak(message):
                    status(message)
                    if not self.stop_event.is_set():
                        voice.speak(message)

                with LocalServer(ROOT, config["ollama_model"], self.stop_event) as server:
                    if self.stop_event.is_set():
                        return
                    status("Starting microphone...")
                    device = resolve_microphone(config.get("microphone"))
                    status("Loading command speech model...")
                    with Speech(path, config["wake_phrase"], self.stop_event, device=device,
                                whisper_path=ROOT / "models" / "faster-whisper-small.en") as speech:
                        def capture_gaze():
                            self.gaze_snapshot = None
                            if self.gaze is not None:
                                try:
                                    point, generation = self.gaze.snapshot()
                                    self.gaze_snapshot = (capture_visual(), point, generation, "")
                                except (RuntimeError, comtypes.COMError) as exc:
                                    self.gaze_snapshot = (None, None, None, str(exc) or "Cannot inspect gaze target.")
                        speech.on_utterance = capture_gaze
                        self.listen_loop(config, speech, server.port, status, speak, shortcut_enabled=True)
        except Exception as exc:
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            with self.shortcut_lock:
                self.shortcut_allowed = False
                self.shortcut_event.clear()
                self.shortcut_requested = False
                self.continuous.clear()
                self.mode_changed.set()
            self.phase("idle")
            self.events.put(("done", ""))

    def listen_loop(self, config, speech, port, status, speak, *, target_snapshot=None, refocus=None,
                    page_snapshot=None, panel_window=None, shortcut_enabled=False, speech_correction=True):
        speak_response = speak

        def speak(message, *, audible=True):
            self.record("Jarvis", message)
            if audible or not speech_correction:
                speak_response(message)
            else:
                status(message)

        def capture_target():
            try:
                return focused_target(), ""
            except RuntimeError as exc:
                return None, str(exc)
            except comtypes.COMError:
                return None, "Windows could not inspect the selected field."

        while not self.stop_event.is_set():
            continuous = self.continuous.is_set()
            self.phase("idle")
            status("Continuous listening active." if continuous else f"Listening for '{config['wake_phrase']}'.")
            if continuous:
                with self.shortcut_lock:
                    self.mode_changed.clear()
                    if not self.continuous.is_set():
                        continue
                transcript = speech.listen(timeout=12, trigger=self.mode_changed,
                                           on_processing=lambda: self.phase("processing"))
                if self.stop_event.is_set():
                    break
                if self.mode_changed.is_set() or not self.continuous.is_set():
                    continue
                if not transcript:
                    continue
                shortcut = False
                wake_result = True
            elif shortcut_enabled:
                with self.shortcut_lock:
                    self.shortcut_allowed = True
                wake_result = speech.listen(wake=True, trigger=self.shortcut_event)
                with self.shortcut_lock:
                    shortcut = (self.shortcut_requested or
                                (self.shortcut_event.is_set() and not self.mode_changed.is_set()))
                    self.shortcut_requested = False
                    self.shortcut_event.clear()
                    self.shortcut_allowed = False
                if self.continuous.is_set() and not shortcut:
                    continue
            else:
                wake_result = speech.listen(wake=True)
                shortcut = False
            if self.stop_event.is_set():
                break
            if not shortcut and not wake_result:
                continue
            command_target = None
            if continuous:
                pass
            elif shortcut:
                if target_snapshot is None:
                    captured = capture_target()
                    if captured[0] is not None:
                        command_target = captured

                def ready():
                    self.phase("command")
                    status("Listening for your request.")

                transcript = speech.listen(timeout=12, on_ready=ready)
            else:
                self.phase("command")
                status("Listening for your request.")
                if self.stop_event.is_set():
                    break
                status("Listening for your request.")
                transcript = speech.listen(timeout=12)
            if not transcript:
                speak("I did not hear a request.")
                continue
            command_gaze_snapshot = self.gaze_snapshot
            if normalized(transcript) in ("stop", "stop listening", "go to sleep"):
                self.record("You", transcript)
                self.events.put(("heard", transcript))
                speak("Stopping.", audible=False)
                self.stop_event.set()
                break
            if target_snapshot is not None:
                target, target_error = target_snapshot
            elif command_target is not None:
                target, target_error = command_target
            else:
                target, target_error = capture_target()
            sensitive = target is not None and target.is_password
            is_dictation = bool(re.match(r"\s*(?:please\s+)?(?:type|write|dictate)\b", transcript, re.IGNORECASE))
            displayed_transcript = ("[dictation hidden]" if sensitive or (is_dictation and target is None)
                                    else transcript)
            self.record("You", "[dictation text omitted]" if is_dictation else displayed_transcript)
            self.events.put(("heard", displayed_transcript))
            try:
                self.phase("processing")
                status(f"Heard: {displayed_transcript} (processing locally)")
                results = queue.Queue(maxsize=1)
                installed_app = None
                app_name = None if pointer_request(transcript) else application_request(transcript)
                if app_name and normalized(app_name) not in {normalized(name) for name in config["apps"]}:
                    installed_app = find_installed_app(app_name)

                def run_model():
                    try:
                        intent = (Intent("launch", app=app_name) if installed_app is not None
                                  else interpret(transcript, config["apps"], config["ollama_model"], port))
                        inferred = False
                        try:
                            verify_transcript(intent, transcript)
                            needs_suggestion = intent.action in ("unsupported", "clarify")
                        except ValueError:
                            needs_suggestion = True
                        if (speech_correction and needs_suggestion and not is_dictation
                                and not re.search(r"\.|\bdot\b", transcript, re.IGNORECASE)):
                            verify_transcript(Intent("unsupported"), transcript)
                            proposal = suggest_intent(transcript, config["apps"], config["ollama_model"], port)
                            if proposal.action not in ("unsupported", "clarify"):
                                intent = proposal
                                inferred = True
                        results.put((True, (intent, inferred)))
                    except Exception as exc:
                        results.put((False, exc))

                threading.Thread(target=run_model, daemon=True).start()
                while not self.stop_event.is_set():
                    try:
                        ok, result = results.get(timeout=0.2)
                        break
                    except queue.Empty:
                        pass
                if self.stop_event.is_set():
                    break
                if not ok:
                    raise result
                intent, inferred = result
                website_source = transcript
                website_recovered = False
                if inferred:
                    suggestion = describe_suggestion(intent, transcript)
                    self.phase("confirmation")
                    speak(f"Did you mean {suggestion}? Say confirm or cancel.")
                    status(f"Confirm suggested action: {suggestion}")
                    answer = speech.listen(timeout=8)
                    if self.stop_event.is_set():
                        break
                    if answer.strip().lower() not in ("confirm", "yes confirm"):
                        speak("Cancelled.", audible=False)
                        continue
                else:
                    try:
                        verify_transcript(intent, transcript)
                    except ValueError:
                        verify_transcript(Intent("unsupported"), transcript)
                        if not re.search(r"\.|\bdot\b", transcript, re.IGNORECASE):
                            raise
                        intent = Intent("clarify")
                if intent.action in ("unsupported", "clarify") and re.search(
                    r"\.|\bdot\b", transcript, re.IGNORECASE
                ):
                    self.phase("command")
                    speak("I may have heard a website. Say only the domain, or say cancel.")
                    if self.stop_event.is_set():
                        break
                    status("Listening for the website domain.")
                    answer = speech.listen(timeout=12)
                    if self.stop_event.is_set():
                        break
                    if not answer:
                        speak("I did not hear a website domain.")
                        continue
                    self.record("You", answer)
                    self.events.put(("heard", answer))
                    if normalized(answer) == "cancel":
                        speak("Cancelled.", audible=False)
                        continue
                    verify_transcript(Intent("unsupported"), answer)
                    website_source = "open " + answer
                    website = website_request(website_source)
                    if website is None:
                        raise ValueError("Please say a complete website domain, such as example dot com.")
                    intent = Intent("navigate", text=website[0])
                    verify_transcript(intent, website_source)
                    website_recovered = True
                if intent.action == "launch":
                    if self.stop_event.is_set():
                        break
                    if installed_app is not None:
                        launch_installed_app(installed_app)
                    else:
                        launch(config["apps"][intent.app])
                    speak(f"Launch requested for {intent.app}.", audible=False)
                elif intent.action in ("gaze_click", "gaze_right_click"):
                    if command_gaze_snapshot is None:
                        raise RuntimeError("Enable and calibrate eye tracking before saying click.")
                    gaze_page, gaze_point, gaze_generation, gaze_error = command_gaze_snapshot
                    if gaze_page is None:
                        raise RuntimeError(gaze_error)
                    matches = find_gaze_target(gaze_page, gaze_point, self.stop_event)
                    if self.stop_event.is_set():
                        continue
                    if not matches:
                        speak("No visible control or text found near your gaze.")
                        continue
                    if len(matches) > 10:
                        speak("There are more than ten targets near your gaze. Please look more precisely.")
                        continue
                    selected = matches[0]
                    if len(matches) > 1:
                        self.phase("command")
                        choices = "; ".join(f"{i}. {item.name}" for i, item in enumerate(matches, 1))
                        speak("Choose a gaze target by number, or cancel. "
                              f"Items are ordered top to bottom, then left to right: {choices}")
                        status("Choose a gaze target.")
                        answer = speech.listen(timeout=12)
                        if self.stop_event.is_set():
                            break
                        choice = choice_number(answer)
                        if not 1 <= choice <= len(matches):
                            speak("Cancelled: no valid gaze target was selected.")
                            continue
                        selected = matches[choice - 1]
                    if self.gaze is None or not self.gaze.is_current(gaze_generation):
                        raise RuntimeError("Eye tracking was stopped; nothing was clicked.")
                    if intent.action == "gaze_right_click":
                        activated = invoke_gaze_target(gaze_page, selected, self.stop_event, button="right")
                    else:
                        activated = invoke_gaze_target(gaze_page, selected, self.stop_event)
                    if activated:
                        speak(f"Activation requested for {selected.name}.", audible=False)
                elif intent.action in ("new_tab", "open_chrome_tab"):
                    if "chrome" not in config["apps"]:
                        raise RuntimeError("Configure Chrome before opening a tab.")
                    if new_chrome_tab(config["apps"]["chrome"], self.stop_event,
                                      open_if_missing=intent.action == "open_chrome_tab"):
                        speak("New tab shortcut sent to Chrome.", audible=False)
                elif intent.action == "navigate":
                    if "chrome" not in config["apps"]:
                        raise RuntimeError("Configure Chrome before opening a website.")
                    website = website_request(website_source)
                    if website is None:
                        raise ValueError("The website was not clearly heard; please repeat the request.")
                    if website_recovered or website[1]:
                        self.phase("confirmation")
                        speak(f"I heard {intent.text}. Open this website? Say confirm or cancel.")
                        status(f"Confirm website: {intent.text}")
                        answer = speech.listen(timeout=8)
                        if self.stop_event.is_set():
                            break
                        if answer.strip().lower() not in ("confirm", "yes confirm"):
                            speak("Cancelled.", audible=False)
                            continue
                    if open_website(config["apps"]["chrome"], intent.text, self.stop_event):
                        speak(f"Requested {intent.text} in Chrome.", audible=False)
                elif intent.action in ("page_click", "page_right_click", "page_new_tab"):
                    visual = False
                    if page_snapshot is None:
                        visual_page = capture_visual()
                        chrome_path = config["apps"].get("chrome")
                        is_chrome = (chrome_path and
                                     os.path.normcase(os.path.abspath(chrome_path)) ==
                                     os.path.normcase(os.path.abspath(visual_page.executable)))
                        if is_chrome:
                            try:
                                page = capture_page(chrome_path)
                            except PageUnavailable:
                                matches = []
                            else:
                                if (page.window, page.process) != (visual_page.window, visual_page.process):
                                    raise RuntimeError("The active window changed; nothing was clicked.")
                                matches = find_matches(page, chrome_path, panel_window,
                                                       intent.text, self.stop_event)
                        else:
                            matches = []
                        if not matches and not self.stop_event.is_set() and intent.action != "page_new_tab":
                            visual = True
                            page = visual_page
                            matches = find_visual_matches(page, intent.text, self.stop_event)
                    else:
                        page, page_error = page_snapshot
                        if page is None:
                            raise RuntimeError(page_error)
                        if "chrome" not in config["apps"]:
                            raise RuntimeError("Configure Chrome before navigating a page.")
                        matches = find_matches(page, config["apps"]["chrome"], panel_window,
                                               intent.text, self.stop_event)
                    if self.stop_event.is_set():
                        break
                    if not matches:
                        speak(f"No visible matching {'text' if visual else 'link or button'} found for {intent.text}.")
                        continue
                    if intent.action == "page_new_tab":
                        matches = [item for item in matches if item.kind == "HyperlinkControl"]
                        if not matches:
                            speak("No matching link can be opened in a new tab.")
                            continue
                    if len(matches) > 10:
                        speak("There are more than ten matching page elements. Please be more specific.")
                        continue
                    selected = matches[0]
                    if len(matches) > 1:
                        self.phase("command")
                        choices = "; ".join(f"{i}. {item.name} ({'text' if visual else 'link' if item.kind == 'HyperlinkControl' else 'button'})"
                                            for i, item in enumerate(matches, 1))
                        speak(f"Choose a page item by number, or cancel. "
                              f"Items are ordered top to bottom, then left to right: {choices}")
                        status("Choose a page item.")
                        answer = speech.listen(timeout=12)
                        if self.stop_event.is_set():
                            break
                        choice = choice_number(answer)
                        if not 1 <= choice <= len(matches):
                            speak("Cancelled: no valid page item was selected.")
                            continue
                        selected = matches[choice - 1]
                    if intent.action == "page_right_click":
                        activated = (invoke_visual_match(page, selected, self.stop_event, button="right") if visual
                                     else invoke_match(page, config["apps"]["chrome"], panel_window,
                                                       selected, self.stop_event, button="right"))
                    elif intent.action == "page_new_tab":
                        activated = invoke_match(page, config["apps"]["chrome"], panel_window,
                                                 selected, self.stop_event, button="middle")
                    else:
                        activated = (invoke_visual_match(page, selected, self.stop_event) if visual
                                     else invoke_match(page, config["apps"]["chrome"], panel_window,
                                                       selected, self.stop_event))
                    if activated:
                        speak(f"Activation requested for {selected.name}.", audible=False)
                elif intent.action == "dictate":
                    if target is None:
                        speak(target_error)
                        continue
                    if refocus is not None and not refocus():
                        if not self.stop_event.is_set():
                            speak("Cancelled: the target field was not selected in time.")
                        continue
                    if dictate(target, intent.text, self.stop_event):
                        speak("Text input sent.", audible=False)
                elif intent.action == "clarify":
                    speak("Please repeat with a specific supported action.")
                else:
                    speak("That action is not supported.")
            except (OSError, RuntimeError, ValueError) as exc:
                speak(str(exc))


def main():
    from .ui import main as run_ui
    return run_ui()


if __name__ == "__main__":
    sys.exit(main())
