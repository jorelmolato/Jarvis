import threading
import unittest
from unittest.mock import Mock, patch

from jarvis.audio import Speech


class AudioTests(unittest.TestCase):
    @patch("jarvis.audio.KaldiRecognizer")
    @patch("jarvis.audio.Model")
    @patch("jarvis.audio.sd.RawInputStream")
    def test_buffers_audio_only_during_listening(self, stream, model, recognizer):
        callback = None

        def create_stream(**kwargs):
            nonlocal callback
            callback = kwargs["callback"]
            return Mock()

        stream.side_effect = create_stream
        recognizer.return_value.AcceptWaveform.return_value = True
        recognizer.return_value.Result.return_value = '{"text":"hey jarvis"}'
        stop = threading.Event()
        with Speech("unused", "hey jarvis", stop) as speech:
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


if __name__ == "__main__":
    unittest.main()
