import queue
import threading

import uiautomation as auto

from .app import Assistant, ROOT
from .server import LocalServer


class TextSpeech:
    def __init__(self, command, stop, events):
        self.command = command
        self.stop = stop
        self.events = events
        self.answers = queue.Queue(maxsize=1)
        self.woken = False
        self.command_sent = False

    def listen(self, *, wake=False, timeout=None):
        if wake:
            if self.woken:
                self.stop.set()
                return ""
            self.woken = True
            return "text"
        if not self.command_sent:
            self.command_sent = True
            return self.command
        self.events.put(("text_prompt", ""))
        for _ in range(600):
            if self.stop.is_set():
                return ""
            try:
                return self.answers.get(timeout=0.2)
            except queue.Empty:
                pass
        return ""


class TextCommands:
    def __init__(self):
        self.assistant = Assistant()
        self.events = self.assistant.events
        self.worker = None
        self.speech = None
        self.refocus_event = threading.Event()

    def start(self, config, command, target_snapshot, page_snapshot=None, panel_window=None):
        if self.worker and self.worker.is_alive():
            return False
        self.assistant.stop_event.clear()
        self.refocus_event.clear()
        self.speech = TextSpeech(command, self.assistant.stop_event, self.events)
        self.worker = threading.Thread(target=self.run,
                                       args=(config, target_snapshot, page_snapshot, panel_window), daemon=True)
        self.worker.start()
        return True

    def run(self, config, target_snapshot, page_snapshot, panel_window):
        def status(message):
            self.events.put(("text_status", message))

        def speak(message):
            self.events.put(("text_response", message))

        def refocus():
            self.events.put(("text_refocus", target_snapshot[0].window))
            for _ in range(600):
                if self.assistant.stop_event.is_set():
                    return False
                if self.refocus_event.wait(0.2):
                    return not self.assistant.stop_event.is_set()
            return False

        try:
            with auto.UIAutomationInitializerInThread():
                status("Starting local AI...")
                with LocalServer(ROOT, config["ollama_model"], self.assistant.stop_event) as server:
                    if not self.assistant.stop_event.is_set():
                        self.assistant.listen_loop(config, self.speech, server.port, status, speak,
                                                   target_snapshot=target_snapshot, refocus=refocus,
                                                   page_snapshot=page_snapshot, panel_window=panel_window,
                                                   speech_correction=False)
        except Exception as exc:
            self.events.put(("text_error", f"{type(exc).__name__}: {exc}"))
        finally:
            self.events.put(("text_done", ""))

    def answer(self, answer):
        self.speech.answers.put_nowait(answer)

    def stop(self):
        self.assistant.stop_event.set()
        self.refocus_event.set()
