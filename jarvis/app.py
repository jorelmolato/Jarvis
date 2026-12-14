import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import comtypes.client
import uiautomation as auto

from .audio import Speech
from .intent import interpret, normalized, verify_transcript
from .server import LocalServer
from .windows import dictate, focused_target, launch, new_chrome_tab


ROOT = Path(__file__).resolve().parent.parent


def load_config():
    path = ROOT / "config.json"
    if not path.exists():
        raise RuntimeError("Copy config.example.json to config.json and configure your apps.")
    with path.open(encoding="utf-8") as file:
        config = json.load(file)
    if not isinstance(config, dict):
        raise ValueError("The configuration must be a JSON object.")
    wake = config.get("wake_phrase")
    model = config.get("ollama_model")
    speech = config.get("speech_model")
    apps = config.get("apps")
    fields = config.get("dictation_fields")
    if not isinstance(wake, str) or not wake.strip():
        raise ValueError("Configure a nonempty wake_phrase.")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Configure a nonempty ollama_model.")
    if not isinstance(speech, str) or not speech.strip():
        raise ValueError("Configure a speech_model path.")
    if not isinstance(apps, dict) or not apps:
        raise ValueError("Configure at least one app.")
    for name, executable in apps.items():
        if (not isinstance(name, str) or not name.strip() or name != name.lower()
                or not isinstance(executable, str) or not os.path.isabs(executable)):
            raise ValueError("App names must be lowercase and their executable paths absolute.")
    if not isinstance(fields, list):
        raise ValueError("Configure dictation_fields as a list.")
    for field in fields:
        if (not isinstance(field, dict) or set(field) != {"app", "label"}
                or not isinstance(field["app"], str) or field["app"] not in apps
                or not isinstance(field["label"], str) or not field["label"].strip()):
            raise ValueError("Each dictation field needs a configured app and an exact accessible label.")
    speech_path = Path(speech)
    if not speech_path.is_absolute():
        speech_path = ROOT / speech_path
    if not speech_path.is_dir():
        raise RuntimeError(f"Speech model not found: {speech_path}. See the setup instructions.")
    return config, speech_path


class Assistant:
    def __init__(self, root):
        self.root = root
        self.stop_event = threading.Event()
        self.events = queue.Queue()
        self.worker = None
        self.status = tk.StringVar(value="Stopped. Microphone is off.")
        root.title("Jarvis")
        root.geometry("480x180")
        root.resizable(False, False)
        tk.Label(root, text="Local voice assistant", font=("Segoe UI", 15, "bold")).pack(pady=(15, 5))
        tk.Label(root, textvariable=self.status, wraplength=440).pack(pady=5)
        buttons = tk.Frame(root)
        buttons.pack(pady=10)
        self.start_button = tk.Button(buttons, text="Start listening", command=self.start, width=16)
        self.start_button.pack(side="left", padx=5)
        self.stop_button = tk.Button(buttons, text="Stop", command=self.stop, width=16, state="disabled")
        self.stop_button.pack(side="left", padx=5)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.poll)

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            config, path = load_config()
        except (OSError, ValueError, RuntimeError) as exc:
            messagebox.showerror("Jarvis setup", str(exc))
            return
        self.stop_event.clear()
        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")
        self.status.set("Loading local speech model...")
        self.worker = threading.Thread(target=self.run, args=(config, path), daemon=True)
        self.worker.start()

    def stop(self):
        self.stop_event.set()
        self.status.set("Stopping; waiting for the current operation...")
        self.stop_button.config(state="disabled")

    def close(self):
        self.stop_event.set()
        if self.worker and self.worker.is_alive():
            self.status.set("Stopping...")
            self.root.after(100, self.close)
        else:
            self.root.destroy()

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.set(value)
                elif kind == "error":
                    self.status.set("Stopped. Microphone is off.")
                    messagebox.showerror("Jarvis", value)
                elif kind == "done":
                    self.status.set("Stopped. Microphone is off.")
                    self.start_button.config(state="normal")
                    self.stop_button.config(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def run(self, config, path):
        def status(message):
            self.events.put(("status", message))

        try:
            with auto.UIAutomationInitializerInThread():
                voice = comtypes.client.CreateObject("SAPI.SpVoice")

                def speak(message):
                    status(message)
                    if not self.stop_event.is_set():
                        voice.Speak(message, 1)
                        while not voice.WaitUntilDone(100):
                            if self.stop_event.is_set():
                                voice.Speak("", 3)
                                break

                with LocalServer(ROOT, config["ollama_model"], self.stop_event) as server:
                    if self.stop_event.is_set():
                        return
                    status("Starting microphone...")
                    with Speech(path, config["wake_phrase"], self.stop_event) as speech:
                        self.listen_loop(config, speech, server.port, status, speak)
        except Exception as exc:
            self.events.put(("error", f"{type(exc).__name__}: {exc}"))
        finally:
            self.events.put(("done", ""))

    def listen_loop(self, config, speech, port, status, speak):
        while not self.stop_event.is_set():
            status(f"Listening for '{config['wake_phrase']}'.")
            if not speech.listen(wake=True):
                continue
            speak("Yes?")
            if self.stop_event.is_set():
                break
            status("Listening for your request.")
            transcript = speech.listen(timeout=12)
            if not transcript:
                speak("I did not hear a request.")
                continue
            if normalized(transcript) in ("stop", "stop listening", "go to sleep"):
                speak("Stopping.")
                self.stop_event.set()
                break
            try:
                target = focused_target(config["dictation_fields"], config["apps"])
                target_error = ""
            except RuntimeError as exc:
                target = None
                target_error = str(exc)
            except comtypes.COMError:
                target = None
                target_error = "Windows could not inspect the selected field."
            try:
                status("Interpreting locally...")
                results = queue.Queue(maxsize=1)

                def run_model():
                    try:
                        results.put((True, interpret(transcript, config["apps"], config["ollama_model"], port)))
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
                intent = result
                verify_transcript(intent, transcript)
                if intent.action == "launch":
                    if self.stop_event.is_set():
                        break
                    launch(config["apps"][intent.app])
                    speak(f"Launch requested for {intent.app}.")
                elif intent.action in ("new_tab", "open_chrome_tab"):
                    if "chrome" not in config["apps"]:
                        raise RuntimeError("Configure Chrome before opening a tab.")
                    if new_chrome_tab(config["apps"]["chrome"], self.stop_event,
                                      open_if_missing=intent.action == "open_chrome_tab"):
                        speak("New tab shortcut sent to Chrome.")
                elif intent.action == "dictate":
                    if target is None:
                        speak(target_error)
                        continue
                    speak(f"Type {intent.text} into {target.label}? Say confirm or cancel.")
                    status("Waiting for confirmation.")
                    answer = speech.listen(timeout=8)
                    if self.stop_event.is_set():
                        break
                    if answer.strip().lower() not in ("confirm", "yes confirm"):
                        speak("Cancelled.")
                        continue
                    if dictate(target, intent.text, self.stop_event, config["dictation_fields"], config["apps"]):
                        speak("Text input sent.")
                elif intent.action == "clarify":
                    speak("Please repeat with a specific supported action.")
                else:
                    speak("That action is not supported.")
            except (OSError, RuntimeError, ValueError) as exc:
                speak(str(exc))


def main():
    root = tk.Tk()
    Assistant(root)
    root.mainloop()


if __name__ == "__main__":
    main()
