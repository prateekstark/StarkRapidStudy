"""Speech, with the Kokoro engine and model files of the StarkTTS project."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path

STARKTTS = Path(os.environ.get("STARKTTS_DIR") or Path(__file__).resolve().parents[2] / "StarkTTS")
# Two lecture voices, chosen per document in the app: Heart, a warm expressive
# female voice, and Michael, a warm conversational male — the two that sounded
# most natural, closest to ChatGPT's Sol in character. Delivery is flowing
# (sentences grouped so intonation carries across them) at Kokoro's natural
# speed, with breathing pauses; per-sentence isolation and slowed-down speed
# both sounded robotic when tested.
VOICES = {"heart": "af_heart", "michael": "am_michael"}
LABELS = {"heart": "Heart (female)", "michael": "Michael (male)"}
DEFAULT_VOICE = "heart"
VOICE = os.environ.get("STARKTTS_VOICE", DEFAULT_VOICE)  # an id above, or any raw Kokoro voice name
TEACHER_SPEED = 1.0
TEACHER_SENTENCE_PAUSE = 0.20
TEACHER_CLAUSE_PAUSE = 0.08
DELIVERY = "natural-v3"  # part of the recording key: a delivery change re-records instead of reusing old audio


def resolve(voice: str = VOICE) -> str:
    """The Kokoro voice name for a picker id (unknown ids pass through as raw voice names)."""
    return VOICES.get(voice, voice)

_voice_lock = threading.Lock()


class VoiceError(Exception):
    """Speech is not available. Lessons still work as text."""


@lru_cache(maxsize=1)
def _engine():
    if not (STARKTTS / "starktts/engine.py").exists():
        raise VoiceError(f"StarkTTS was not found at {STARKTTS}.")
    sys.path.append(str(STARKTTS))
    try:
        import onnxruntime
        from starktts.engine import DEFAULT_MODEL_PATH, KokoroEngine

        engine = KokoroEngine()
        # One thread for each real core. More was slower on the 4-core laptop this was measured on.
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = max(1, (os.cpu_count() or 2) // 2)
        engine.kokoro.sess = onnxruntime.InferenceSession(
            str(DEFAULT_MODEL_PATH), options, providers=["CPUExecutionProvider"]
        )
        return engine
    except (ImportError, FileNotFoundError) as exc:
        raise VoiceError(f"The voice could not be loaded: {exc}") from exc


@lru_cache(maxsize=8192)
def key(text: str, voice: str = VOICE) -> str:
    """Names the recording of a text in one voice, so the same words are never recorded twice per voice."""
    return hashlib.sha1(f"{resolve(voice)}\n{DELIVERY}\n{speakable(text)}".encode()).hexdigest()[:20]


def _indian(match: re.Match) -> str:
    """2,76,831 is said as 2 lakh 76 thousand 831."""
    number = int(match.group().replace(",", ""))
    parts = []
    for size, name in ((10**7, "crore"), (10**5, "lakh"), (10**3, "thousand")):
        if number >= size:
            parts.append(f"{number // size} {name}")
            number %= size
    if number:
        parts.append(str(number))
    return " ".join(parts)


def speakable(text: str) -> str:
    """Write out what the voice would otherwise read wrongly or skip."""
    dash = "[\u2013\u2014-]"
    text = re.sub(rf"\b((?:19|20))(\d\d){dash}(\d\d)\b(?!{dash}|\d)", r"\1\2 to \1\3", text)  # 2019-20
    text = re.sub(rf"(?<=\d){dash}(?=\d)", " to ", text)
    text = re.sub(r"₹\s*([\d,.]*\d)((?:\s+(?:lakh|crore|thousand|million|billion))*)", r"\1\2 rupees", text)
    text = re.sub(r"\b\d{1,2}(?:,\d\d)*,\d{3}\b", _indian, text)
    text = re.sub(r"(?<=\d)\s*%", " percent", text)
    text = re.sub(r"(?<=\w)\+", " plus", text)
    text = text.replace("&", " and ").replace("/", " or ")
    return " ".join(text.split())


def speak(text: str, out: Path, voice: str = VOICE) -> float:
    """Write the text as an MP3 and return its length in seconds."""
    import soundfile

    with _voice_lock:
        engine = _engine()
        spoken = speakable(text)
        name = resolve(voice)
        try:  # StarkTTS engines with the flowing delivery controls
            samples = engine.synthesize_text(
                spoken, voice=name, speed=TEACHER_SPEED,
                sentence_pause=TEACHER_SENTENCE_PAUSE, clause_pause=TEACHER_CLAUSE_PAUSE,
                group_chars=220)
        except TypeError:  # an older StarkTTS without those controls: same voice at natural speed
            samples = engine.synthesize_text(spoken, voice=name, speed=TEACHER_SPEED)
    seconds = len(samples) / engine.SAMPLE_RATE
    out.parent.mkdir(parents=True, exist_ok=True)
    wav, tmp = out.with_suffix(".wav"), out.with_suffix(".tmp.mp3")
    try:
        soundfile.write(wav, samples, engine.SAMPLE_RATE)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-b:a", "128k", tmp], check=True, capture_output=True)
        os.replace(tmp, out)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise VoiceError("The speech could not be saved. Is ffmpeg installed?") from exc
    finally:
        wav.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return seconds
