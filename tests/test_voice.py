import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from jarvis.voice import Voice


class VoiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.models = self.root / "models" / "kokoro"
        self.models.mkdir(parents=True)
        (self.models / "kokoro-v1.0.onnx").touch()
        (self.models / "voices-v1.0.bin").touch()
        self.stop = threading.Event()

    @patch("jarvis.voice.sd.OutputStream")
    @patch("jarvis.voice.Kokoro")
    def test_selected_accent_and_volume_are_used(self, kokoro, output):
        model = kokoro.return_value
        model.get_voices.return_value = ["af_heart"]
        model.create.return_value = (np.array([0.4, -0.2], dtype=np.float32), 24000)
        voice = Voice(self.root, "af_heart", 50, self.stop)
        voice.speak("Hello.")
        model.create.assert_called_once_with("Hello.", voice="af_heart", lang="en-us")
        data = output.return_value.__enter__.return_value.write.call_args.args[0]
        np.testing.assert_allclose(data[:, 0], [0.2, -0.1])

    @patch("jarvis.voice.sd.OutputStream")
    @patch("jarvis.voice.Kokoro")
    def test_stop_after_synthesis_suppresses_playback(self, kokoro, output):
        model = kokoro.return_value
        model.get_voices.return_value = ["bm_george"]

        def synthesize(*args, **kwargs):
            self.stop.set()
            return np.array([0.2], dtype=np.float32), 24000

        model.create.side_effect = synthesize
        Voice(self.root, "bm_george", 100, self.stop).speak("Hello.")
        output.assert_not_called()

    @patch("jarvis.voice.sd.OutputStream")
    @patch("jarvis.voice.Kokoro")
    def test_stop_during_playback_aborts_remaining_audio(self, kokoro, output):
        model = kokoro.return_value
        model.get_voices.return_value = ["bm_george"]
        model.create.return_value = (np.ones(4800, dtype=np.float32), 24000)
        stream = output.return_value.__enter__.return_value
        stream.write.side_effect = lambda _: self.stop.set()
        Voice(self.root, "bm_george", 100, self.stop).speak("Hello.")
        stream.write.assert_called_once()
        stream.abort.assert_called_once()

    def test_missing_model_reports_error(self):
        (self.models / "voices-v1.0.bin").unlink()
        with self.assertRaisesRegex(RuntimeError, "voice models are missing"):
            Voice(self.root, "bm_george", 100, self.stop)


if __name__ == "__main__":
    unittest.main()
