"""Multi-voice synthesis on top of epub_to_audiobook's Piper provider."""

import hashlib
import os
import tempfile
import threading
import wave
from pathlib import Path

from audiobook_generator.config.general_config import GeneralConfig
from audiobook_generator.core import audio_io
from audiobook_generator.core.audio_tags import AudioTags
from audiobook_generator.tts_providers.piper_tts_provider import PiperTTSProvider
from piper_tts import PiperVoice, SynthesisConfig

from .voices import parse_voice

SAMPLE_RATE = 22050
_PIPER_LOCK = threading.Lock()  # espeak-ng phonemization is not thread safe
_MODELS: dict[Path, PiperVoice] = {}


class InProcessPiper(PiperTTSProvider):
    """The upstream provider, keeping models loaded instead of starting `piper` for every line of dialogue."""

    def _text_to_speech_local(self, text, output_file, audio_tags):
        model = self.download_voice_model()
        with tempfile.TemporaryDirectory() as directory:
            raw = Path(directory) / "piper.wav"
            with _PIPER_LOCK:
                voice = _MODELS.get(model) or _MODELS.setdefault(model, PiperVoice.load(model))
                config = SynthesisConfig(
                    speaker_id=self.config.piper_speaker, length_scale=self.config.piper_length_scale,
                    sentence_silence=0.2,
                )
                with wave.open(str(raw), "wb") as wav:
                    voice.synthesize_wav(text, wav, config)
            audio_io.run_ffmpeg(
                audio_io.FFMPEG + ["-i", str(raw), "-ar", str(SAMPLE_RATE), "-ac", "1", str(output_file)])


class PiperSynth:
    def __init__(self, voices_dir: Path, language: str = "en-US"):
        voices_dir.mkdir(parents=True, exist_ok=True)
        os.environ["PIPER_MODEL_DIR"] = str(voices_dir)
        self.language = language

    def speak(self, text: str, voice: str, speed: float, output: Path) -> None:
        model, speaker = parse_voice(voice)
        provider = InProcessPiper(GeneralConfig(
            tts="piper", piper_path="piper", model_name=model, piper_speaker=speaker,
            piper_length_scale=round(1 / speed, 3), output_format="wav", language=self.language,
        ))
        partial = output.with_suffix(".partial.wav")
        try:
            provider.text_to_speech(text, str(partial), AudioTags(title="", author="", book_title="", idx=0))
            partial.replace(output)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

    def cached(self, text: str, voice: str, speed: float, cache: Path) -> Path:
        cache.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(f"{voice}\0{speed}\0{text}".encode()).hexdigest()[:24]
        output = cache / f"{key}.wav"
        if not output.is_file():
            self.speak(text, voice, speed, output)
        return output
