import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from jarvis.audio import Speech


class AudioTests(unittest.TestCase):
    @patch("jarvis.audio.KaldiRecognizer")
    @patch("jarvis.audio.Model")
    @patch("jarvis.audio.WhisperModel")
    @patch("jarvis.audio.sd.RawInputStream")
    def test_shortcut_interrupts_wake_listening(self, stream, whisper, model, recognizer):
        stop, trigger = threading.Event(), threading.Event()
        with Speech("unused", "hey jarvis", stop, whisper_path=Path(".")) as speech:
            results = []
            worker = threading.Thread(target=lambda: results.append(speech.listen(wake=True, trigger=trigger)))
            worker.start()
            try:
                self.assertTrue(speech.collecting.wait(2))
                trigger.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(results, [None])
            finally:
                stop.set()
                worker.join(2)

    @patch("jarvis.audio.KaldiRecognizer")
    @patch("jarvis.audio.Model")
    @patch("jarvis.audio.WhisperModel")
    @patch("jarvis.audio.sd.RawInputStream")
    def test_mode_change_interrupts_command_listening(self, stream, whisper, model, recognizer):
        stop, trigger = threading.Event(), threading.Event()
        with Speech("unused", "hey jarvis", stop, whisper_path=Path(".")) as speech:
            results = []
            worker = threading.Thread(target=lambda: results.append(speech.listen(trigger=trigger)))
            worker.start()
            try:
                self.assertTrue(speech.collecting.wait(2))
                trigger.set()
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertEqual(results, [None])
                whisper.return_value.transcribe.assert_not_called()
            finally:
                stop.set()
                worker.join(2)

    @patch("jarvis.audio.KaldiRecognizer")
    @patch("jarvis.audio.Model")
    @patch("jarvis.audio.WhisperModel")
    @patch("jarvis.audio.sd.RawInputStream")
    def test_buffers_audio_only_during_listening(self, stream, whisper, model, recognizer):
        callback = None

        def create_stream(**kwargs):
            nonlocal callback
            callback = kwargs["callback"]
            return Mock()

        stream.side_effect = create_stream
        recognizer.return_value.AcceptWaveform.return_value = True
        recognizer.return_value.Result.return_value = '{"text":"hey jarvis"}'
        stop = threading.Event()
        with Speech("unused", "hey jarvis", stop, whisper_path=Path(".")) as speech:
            callback(b"old", 0, None, None)
            self.assertTrue(speech.samples.empty())
            results = []
            worker = threading.Thread(target=lambda: results.append(speech.listen(wake=True)))
            worker.start()
            try:
                self.assertTrue(speech.collecting.wait(2))
                callback(b"new", 0, None, None)
                worker.join(2)
                self.assertEqual(results, ["hey jarvis"])
                callback(b"later", 0, None, None)
                self.assertTrue(speech.samples.empty())
            finally:
                stop.set()
                worker.join(2)

    @patch("jarvis.audio.KaldiRecognizer")
    @patch("jarvis.audio.Model")
    @patch("jarvis.audio.WhisperModel")
    @patch("jarvis.audio.sd.RawInputStream")
    def test_command_uses_whisper_audio_not_vosk_transcript(self, stream, whisper, model, recognizer):
        callback = None

        def create_stream(**kwargs):
            nonlocal callback
            callback = kwargs["callback"]
            return Mock()

        stream.side_effect = create_stream
        recognizer.return_value.AcceptWaveform.return_value = True
        recognizer.return_value.Result.return_value = '{"text":"wrong words"}'
        whisper.return_value.transcribe.return_value = (iter([Mock(text=" open chrome. ")]), None)
        stop = threading.Event()
        with Speech("unused", "hey jarvis", stop, whisper_path=Path(".")) as speech:
            results = []
            worker = threading.Thread(target=lambda: results.append(speech.listen(timeout=2)))
            worker.start()
            try:
                self.assertTrue(speech.collecting.wait(2))
                callback(np.array([0, 16384, -16384], dtype="<i2").tobytes(), 0, None, None)
                worker.join(2)
                self.assertEqual(results, ["open chrome"])
                args, options = whisper.return_value.transcribe.call_args
                np.testing.assert_array_equal(args[0], np.array([0, 0.5, -0.5], dtype=np.float32))
                self.assertTrue(options["vad_filter"])
                self.assertFalse(speech.collecting.is_set())
            finally:
                stop.set()
                worker.join(2)

    @patch("jarvis.audio.KaldiRecognizer")
    @patch("jarvis.audio.Model")
    @patch("jarvis.audio.WhisperModel")
    @patch("jarvis.audio.sd.RawInputStream")
    def test_whisper_empty_or_cancelled_audio_is_not_a_command(self, stream, whisper, model, recognizer):
        stop = threading.Event()
        whisper.return_value.transcribe.return_value = (iter([]), None)
        with Speech("unused", "hey jarvis", stop, whisper_path=Path(".")) as speech:
            self.assertEqual(speech.transcribe([b"\x00\x00" * 8000]), "")
            stop.set()
            self.assertEqual(speech.transcribe([b"\x00\x00" * 8000]), "")
            whisper.return_value.transcribe.assert_called_once()


if __name__ == "__main__":
    unittest.main()
