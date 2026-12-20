import pytest

from app.voice import key, speakable


@pytest.mark.parametrize("written, said", [
    ("from 2019–20 to 2023-24", "from 2019 to 2020 to 2023 to 2024"),
    ("₹2,76,831 crore", "2 lakh 76 thousand 831 crore rupees"),
    ("₹500 is little", "500 rupees is little"),
    ("1,497 startups, 13,919 people", "1 thousand 497 startups, 13 thousand 919 people"),
    ("5.22% of GDP", "5.22 percent of GDP"),
    ("NIDHI+ registers", "NIDHI plus registers"),
    ("all-women rafting", "all-women rafting"),
    ("pages 16–31", "pages 16 to 31"),
])
def test_figures_are_written_out(written, said):
    assert speakable(written) == said


def test_key_depends_on_text_and_voice():
    assert key("a") == key("a") != key("b")
    assert key("a", "af_heart") != key("a", "am_michael")


def test_two_lecture_voices_with_natural_delivery(monkeypatch):
    import hashlib

    import app.voice as voice_module

    monkeypatch.delenv("STARKTTS_VOICE", raising=False)
    assert voice_module.VOICES == {"heart": "af_heart", "michael": "am_michael"}
    assert voice_module.TEACHER_SPEED == 1.0
    assert voice_module.resolve("michael") == "am_michael"
    assert voice_module.resolve("af_bella") == "af_bella"  # raw Kokoro names still work
    expected = hashlib.sha1(f"af_heart\n{voice_module.DELIVERY}\n{speakable('hello')}".encode()).hexdigest()[:20]
    assert key("hello", "heart") == expected
    assert key("hello", "heart") != key("hello", "michael")  # each voice records separately
