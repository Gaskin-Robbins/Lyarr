"""Synthesize and cache audiobook segments from Piper or Kokoro."""

import hashlib
import os
import tempfile
import threading
import wave
from pathlib import Path
from typing import Protocol

import numpy as np
import onnxruntime
from audiobook_generator.config.general_config import GeneralConfig
from audiobook_generator.core import audio_io
from audiobook_generator.core.audio_tags import AudioTags
from audiobook_generator.tts_providers.piper_tts_provider import PiperTTSProvider
from kokoro_onnx import Kokoro
from piper_tts import PiperVoice, SynthesisConfig
from requests import get

from .voices import kokoro_locale, parse_voice, voice_provider

SAMPLE_RATE = 22050
_PIPER_LOCK = threading.Lock()  # espeak-ng phonemization is not thread safe
_MODELS: dict[Path, PiperVoice] = {}
_KOKORO_LOCK = threading.Lock()
_KOKORO_MODELS: dict[Path, Kokoro] = {}
_KOKORO_RELEASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"


class Synthesizer(Protocol):
    def cached(self, text: str, voice: str, speed: float, cache: Path) -> Path: ...


class _CachedSynth:
    def speak(self, text: str, voice: str, speed: float, output: Path) -> None:
        raise NotImplementedError

    def cached(self, text: str, voice: str, speed: float, cache: Path) -> Path:
        cache.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(f"{voice}\0{speed}\0{text}".encode()).hexdigest()[:24]
        output = cache / f"{key}.wav"
        if not output.is_file():
            self.speak(text, voice, speed, output)
        return output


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


class PiperSynth(_CachedSynth):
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


def _kokoro_asset(directory: Path, filename: str) -> Path:
    path = directory / filename
    if not path.is_file():
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=directory) as staging:
            partial = Path(staging) / f"{filename}.partial"
            with get(f"{_KOKORO_RELEASE}/{filename}", stream=True, timeout=(10, 60)) as response:
                response.raise_for_status()
                with partial.open("wb") as output:
                    for chunk in response.iter_content(1024 * 1024):
                        output.write(chunk)
            partial.replace(path)
    return path


class KokoroSynth(_CachedSynth):
    def __init__(self, voices_dir: Path):
        self.directory = voices_dir.resolve() / "kokoro"

    def speak(self, text: str, voice: str, speed: float, output: Path) -> None:
        if voice_provider(voice) != "kokoro":
            raise ValueError(f"Invalid Kokoro voice: {voice!r}")
        name, _ = parse_voice(voice)
        with _KOKORO_LOCK:
            model = _KOKORO_MODELS.get(self.directory)
            if model is None:
                model_path = _kokoro_asset(self.directory, "kokoro-v1.0.onnx")
                voices_path = _kokoro_asset(self.directory, "voices-v1.0.bin")
                cuda = os.environ.get("ONNX_PROVIDER") == "CUDAExecutionProvider"
                if cuda:
                    onnxruntime.preload_dlls(directory="")
                model = Kokoro(str(model_path), str(voices_path))
                if cuda and "CUDAExecutionProvider" not in model.sess.get_providers():
                    raise OSError("Kokoro could not initialize CUDA. Check the NVIDIA driver and container GPU access.")
                _KOKORO_MODELS[self.directory] = model
            samples, rate = model.create(text, voice=name, speed=speed, lang=kokoro_locale(name).lower())
        if not samples.size:
            raise ValueError("Kokoro did not generate audio for this text")
        with tempfile.TemporaryDirectory(dir=output.parent) as staging:
            raw = Path(staging) / "kokoro.wav"
            partial = Path(staging) / "audio.partial.wav"
            with wave.open(str(raw), "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                wav.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
            audio_io.run_ffmpeg(audio_io.FFMPEG + [
                "-i", str(raw), "-ar", str(SAMPLE_RATE), "-ac", "1", "-c:a", "pcm_s16le", str(partial),
            ])
            partial.replace(output)


class MultiSynth:
    def __init__(self, voices_dir: Path, language: str = "en-US"):
        self.piper = PiperSynth(voices_dir, language)
        self.kokoro = KokoroSynth(voices_dir)

    def _synth(self, voice: str) -> _CachedSynth:
        return self.kokoro if voice_provider(voice) == "kokoro" else self.piper

    def speak(self, text: str, voice: str, speed: float, output: Path) -> None:
        self._synth(voice).speak(text, voice, speed, output)

    def cached(self, text: str, voice: str, speed: float, cache: Path) -> Path:
        return self._synth(voice).cached(text, voice, speed, cache)
