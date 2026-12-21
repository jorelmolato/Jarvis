import json
import queue
import threading
import time

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel
from vosk import KaldiRecognizer, Model, SetLogLevel


def microphones():
    hosts = sd.query_hostapis()
    devices = sd.query_devices()
    return [
        (index, {"name": device["name"], "hostapi": hosts[device["hostapi"]]["name"]})
        for index, device in enumerate(devices) if device["max_input_channels"] > 0
    ]


def resolve_microphone(selection):
    if selection is None:
        device = sd.default.device[0]
        if device is None or device < 0:
            raise RuntimeError("No default microphone is available.")
    else:
        matches = [index for index, identity in microphones() if identity == selection]
        if len(matches) != 1:
            raise RuntimeError("The selected microphone is unavailable or ambiguous. Choose it again in settings.")
        device = matches[0]
    try:
        sd.check_input_settings(device=device, channels=1, dtype="int16", samplerate=16000)
    except (sd.PortAudioError, ValueError) as exc:
        raise RuntimeError("The selected microphone does not support 16 kHz mono input.") from exc
    return device


class Speech:
    def __init__(self, path, wake_phrase, stop, device=None, *, whisper_path):
        SetLogLevel(-1)
        self.model = Model(str(path))
        if not whisper_path.is_dir():
            raise RuntimeError(f"Command speech model not found: {whisper_path}. See the setup instructions.")
        self.command_model = WhisperModel(str(whisper_path), device="cpu", compute_type="int8",
                                          local_files_only=True)
        self.wake_phrase = wake_phrase.lower().strip()
        self.stop = stop
        self.device = device
        self.samples = queue.Queue(maxsize=80)
        self.collecting = threading.Event()
        self.stream = None
        self.on_utterance = None

    def __enter__(self):
        def callback(indata, frames, timing, status):
            if not self.collecting.is_set():
                return
            if status:
                self.audio_error = str(status)
            try:
                self.samples.put_nowait(bytes(indata))
            except queue.Full:
                self.audio_error = "Microphone buffer overflowed."

        self.audio_error = None
        self.stream = sd.RawInputStream(
            samplerate=16000, blocksize=4000, dtype="int16",
            channels=1, callback=callback, device=self.device,
        )
        try:
            self.stream.start()
        except Exception:
            self.stream.close()
            raise
        return self

    def __exit__(self, *args):
        try:
            self.stream.stop()
        finally:
            self.stream.close()

    def clear(self):
        while True:
            try:
                self.samples.get_nowait()
            except queue.Empty:
                return

    def transcribe(self, chunks):
        if not chunks or self.stop.is_set():
            return ""
        audio = np.frombuffer(b"".join(chunks), dtype="<i2").astype(np.float32) / 32768.0
        segments, _ = self.command_model.transcribe(
            audio, language="en", beam_size=5, vad_filter=True, condition_on_previous_text=False)
        texts = []
        for segment in segments:
            if self.stop.is_set():
                return ""
            texts.append(segment.text.strip())
        return " ".join(text for text in texts if text).rstrip(".,?!")

    def listen(self, *, wake=False, timeout=None, trigger=None, on_ready=None, on_processing=None):
        grammar = json.dumps([self.wake_phrase, "[unk]"]) if wake else None
        recognizer = (KaldiRecognizer(self.model, 16000, grammar)
                      if grammar else KaldiRecognizer(self.model, 16000))
        deadline = time.monotonic() + timeout if timeout else None
        chunks = []
        self.clear()
        self.collecting.set()
        try:
            if on_ready:
                on_ready()
            while not self.stop.is_set() and (deadline is None or time.monotonic() < deadline):
                if trigger is not None and trigger.is_set():
                    return None
                if self.audio_error:
                    raise RuntimeError(self.audio_error)
                try:
                    data = self.samples.get(timeout=0.2)
                except queue.Empty:
                    continue
                if trigger is not None and trigger.is_set():
                    return None
                if not wake:
                    chunks.append(data)
                if recognizer.AcceptWaveform(data):
                    if wake:
                        text = json.loads(recognizer.Result()).get("text", "").strip()
                        if text == self.wake_phrase:
                            return text
                    else:
                        recognizer.Result()
                        self.collecting.clear()
                        if on_processing:
                            on_processing()
                        if self.on_utterance:
                            self.on_utterance()
                        text = self.transcribe(chunks)
                        chunks.clear()
                        if text or self.stop.is_set():
                            return text
                        self.clear()
                        self.collecting.set()
            if not wake and not self.stop.is_set():
                self.collecting.clear()
                if on_processing and chunks:
                    on_processing()
                if self.on_utterance and chunks:
                    self.on_utterance()
                return self.transcribe(chunks)
            return ""
        finally:
            self.collecting.clear()
