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
# Teaching delivery: af_bella enunciates most clearly of the Kokoro voices, spoken
# a little slower with real pauses between sentences (see StarkTTS TEACHER_*).
VOICE = os.environ.get("STARKTTS_VOICE", "af_bella")
TEACHER_SPEED = 0.92
TEACHER_SENTENCE_PAUSE = 0.22
TEACHER_CLAUSE_PAUSE = 0.08
DELIVERY = "teacher-v2"  # part of the recording key: a delivery change re-records instead of reusing old audio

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


def key(text: str, voice: str = VOICE) -> str:
    """Names the recording of a text, so the same words are never recorded twice."""
    return hashlib.sha1(f"{voice}\n{DELIVERY}\n{speakable(text)}".encode()).hexdigest()[:20]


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
        try:  # StarkTTS engines with the teaching delivery controls
            samples = engine.synthesize_text(
                spoken, voice=voice, speed=TEACHER_SPEED,
                sentence_pause=TEACHER_SENTENCE_PAUSE, clause_pause=TEACHER_CLAUSE_PAUSE)
        except TypeError:  # an older StarkTTS without those controls: same voice, slower pace
            samples = engine.synthesize_text(spoken, voice=voice, speed=TEACHER_SPEED)
    seconds = len(samples) / engine.SAMPLE_RATE
    out.parent.mkdir(parents=True, exist_ok=True)
    wav, tmp = out.with_suffix(".wav"), out.with_suffix(".tmp.mp3")
    try:
        soundfile.write(wav, samples, engine.SAMPLE_RATE)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", wav, "-b:a", "64k", tmp], check=True, capture_output=True)
        os.replace(tmp, out)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise VoiceError("The speech could not be saved. Is ffmpeg installed?") from exc
    finally:
        wav.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return seconds
