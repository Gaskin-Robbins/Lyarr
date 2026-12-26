"""Piper voice choices. A voice id is a Piper model name, plus `#N` for a speaker of a multi-speaker model."""

import re

from audiobook_generator.tts_providers.piper_tts_provider import voice_data

from .characters import NARRATOR, UNKNOWN

_ENGLISH = {
    "en_US": {
        "female": ["lessac-medium", "amy-medium", "hfc_female-medium", "kristin-medium", "ljspeech-medium",
                   "kathleen-low"],
        "male": ["ryan-medium", "joe-medium", "hfc_male-medium", "john-medium", "norman-medium", "bryce-medium",
                 "kusal-medium", "danny-low"],
    },
    "en_GB": {
        "female": ["cori-medium", "alba-medium", "jenny_dioco-medium", "southern_english_female-low"],
        "male": ["alan-medium", "northern_english_male-medium"],
    },
}
_VOICE_ID = re.compile(r"(?P<model>[a-z]{2,3}_[A-Z]{2}-[^-#/\\.]+-(?:x_low|low|medium|high))(?:#(?P<speaker>\d+))?")


def parse_voice(voice: str) -> tuple[str, int | None]:
    match = _VOICE_ID.fullmatch(voice or "")
    if not match:
        raise ValueError(f"Invalid Piper voice: {voice!r}")
    language, name, quality = match["model"].split("-")
    qualities = voice_data.get(language, {}).get(name, {})
    if quality not in qualities:
        raise ValueError(f"Unknown Piper voice: {voice}")
    speaker = None if match["speaker"] is None else int(match["speaker"])
    if speaker is not None and speaker > (qualities[quality] or 0):
        raise ValueError(f"Voice {match['model']} has no speaker {speaker}")
    return match["model"], speaker


def voice_label(voice: str) -> str:
    model, speaker = parse_voice(voice)
    language, name, _ = model.split("-")
    label = f"{name.replace('_', ' ').title()} ({language.replace('_', '-')})"
    return label if speaker is None else f"{label} speaker {speaker}"


def _locales(language: str) -> list[str]:
    code = language.replace("-", "_")
    base = code.split("_")[0].lower()
    if base == "en":
        return ["en_GB", "en_US"] if code.lower() == "en_gb" else ["en_US", "en_GB"]
    matches = [locale for locale in voice_data if locale.split("_")[0] == base]
    return sorted(matches, key=lambda locale: locale.lower() != code.lower()) or ["en_US", "en_GB"]


def list_voices(language: str) -> list[dict]:
    voices = []
    for locale in _locales(language):
        curated = {
            f"{locale}-{model}": gender
            for gender, models in _ENGLISH.get(locale, {}).items() for model in models
        }
        every = [f"{locale}-{name}-{quality}" for name, qualities in voice_data[locale].items()
                 for quality in qualities]
        for voice in [*curated, *(v for v in every if v not in curated)]:
            _, name, quality = voice.split("-")
            voices.append({
                "id": voice, "label": f"{voice_label(voice)} · {quality}", "gender": curated.get(voice, ""),
                "recommended": voice in curated, "speakers": (voice_data[locale][name][quality] or 0) + 1,
            })
    return voices


def default_assignments(cast: list[dict], language: str) -> dict[str, str]:
    """Give the most prominent characters distinct voices that match their gender."""
    voices = list_voices(language)
    preferred = [v for v in voices if v["recommended"]] or [v for v in voices if v["speakers"] == 1] or voices
    pools = {g: [v["id"] for v in preferred if v["gender"] == g] for g in ("female", "male")}
    everyone = [v["id"] for v in preferred]
    narrator = everyone[0]
    used = {narrator}
    assignments = {NARRATOR: narrator}
    for index, character in enumerate(c for c in cast if c["id"] not in (NARRATOR, UNKNOWN)):
        gender = character["gender"] or ("male" if index % 2 else "female")
        pool = pools.get(gender) or everyone
        voice = next((v for v in pool if v not in used), pool[index % len(pool)])
        used.add(voice)
        assignments[character["id"]] = voice
    assignments[UNKNOWN] = narrator
    return assignments
