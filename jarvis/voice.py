import sounddevice as sd
from kokoro_onnx import Kokoro


VOICES = {
    "bm_george": ("British - George (male)", "en-gb"),
    "bf_emma": ("British - Emma (female)", "en-gb"),
    "am_michael": ("American - Michael (male)", "en-us"),
    "af_heart": ("American - Heart (female)", "en-us"),
}
DEFAULT_VOICE = "bm_george"


class Voice:
    def __init__(self, root, voice, volume, stop):
        model = root / "models" / "kokoro" / "kokoro-v1.0.onnx"
        voices = root / "models" / "kokoro" / "voices-v1.0.bin"
        if not model.is_file() or not voices.is_file():
            raise RuntimeError("Kokoro voice models are missing. Run setup-voice.ps1.")
        if voice not in VOICES:
            raise ValueError("Choose a supported voice in settings.")
        self.model = Kokoro(str(model), str(voices))
        if voice not in self.model.get_voices():
            raise RuntimeError(f"The Kokoro voice model does not contain {voice}.")
        self.voice = voice
        self.language = VOICES[voice][1]
        self.volume = volume / 100
        self.stop = stop

    def speak(self, message):
        if self.stop.is_set() or self.volume == 0:
            return
        samples, rate = self.model.create(message, voice=self.voice, lang=self.language)
        if self.stop.is_set():
            return
        samples = (samples * self.volume).astype("float32", copy=False).reshape(-1, 1)
        with sd.OutputStream(samplerate=rate, channels=1, dtype="float32") as output:
            for start in range(0, len(samples), max(1, rate // 10)):
                if self.stop.is_set():
                    output.abort()
                    break
                output.write(samples[start:start + max(1, rate // 10)])
