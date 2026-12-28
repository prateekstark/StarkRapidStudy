"""Tests for interactive tutor Q&A, quizzes, study log/streak stats, and bulk card saving."""
import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import engines, lecture, prepare, server, tutor, voice
from app.lines import Line


def make_pdf(pages=3):
    out, sheets = io.BytesIO(), [Image.new("RGB", (200, 100), "white") for _ in range(pages)]
    sheets[0].save(out, "PDF", save_all=True, append_images=sheets[1:])
    return out.getvalue()


PDF = make_pdf(3)


def fake_page(page_num=1):
    steps = [
        lecture.Step(
            heading="Main point",
            line_ids=[1],
            narration="Tourism contributes 5.22% of GDP.",
            background="Important for GS3.",
            exam_tag="both",
            key_facts=["5.22% of GDP"],
            card=lecture.Card(q="What share of GDP comes from tourism?", a="5.22%"),
        ),
        lecture.Step(
            heading="Jobs impact",
            line_ids=[1],
            narration="It supports 8.46 crore jobs.",
            background="",
            exam_tag="prelims",
            key_facts=["8.46 crore jobs"],
            card=lecture.Card(q="How many jobs does tourism support?", a="8.46 crore"),
        ),
    ]
    return lecture.Page(title=f"Page {page_num}", skip=False, steps=steps)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(engines, "explain", lambda *a, **k: fake_page(1))
    monkeypatch.setattr(voice, "speak", lambda text, out, **kw: (out.parent.mkdir(exist_ok=True), out.write_bytes(b"mp3")))
    monkeypatch.setattr(
        prepare,
        "find_lines",
        lambda pdf, page, image: [Line(id=1, text="Tourism 5.22% GDP, 8.46 crore jobs", box=(0.1, 0.1, 0.8, 0.2), source="ocr")],
    )
    monkeypatch.setattr(
        server,
        "find_lines",
        lambda pdf, page, image: [Line(id=1, text="Tourism 5.22% GDP, 8.46 crore jobs", box=(0.1, 0.1, 0.8, 0.2), source="ocr")],
    )
    with TestClient(server.create_app(tmp_path), base_url="http://127.0.0.1:8460") as c:
        yield c


def _add_doc(client):
    r = client.post("/api/docs", files={"file": ("Tourism.pdf", PDF)})
    assert r.status_code == 201
    return r.json()["id"]


def _wait_ready(client, doc_id, page=1, mode="quick"):
    deadline = time.time() + 8
    while time.time() < deadline:
        s = client.post(f"/api/docs/{doc_id}/watch", json={"page": page, "step": 0, "mode": mode}).json()
        if s["status"] == "ready":
            return s
        time.sleep(0.03)
    pytest.fail("page never became ready")


def test_parse_quiz_validates_schema_and_options():
    valid = {
        "title": "Tourism Quiz",
        "questions": [
            {
                "q": "What share of GDP does tourism contribute?",
                "options": ["2.1%", "5.22%", "8.46%", "10.0%"],
                "correct": 1,
                "explanation": "The page states tourism contributes 5.22% of GDP.",
                "exam_tag": "prelims",
            }
        ],
    }
    parsed = tutor.parse_quiz(valid)
    assert parsed.title == "Tourism Quiz"
    assert parsed.questions[0].correct == 1

    bad = {"title": "Bad", "questions": [{"q": "Q?", "options": ["a", "b"], "correct": 0, "explanation": "x", "exam_tag": "none"}]}
    with pytest.raises(tutor.QuizError):
        tutor.parse_quiz(bad)


def test_tutor_qa_persists_and_clears(client, monkeypatch):
    doc = _add_doc(client)
    monkeypatch.setattr(tutor, "ask_tutor", lambda *a, **k: "Tourism is vital because it creates 8.46 crore jobs.")

    assert client.get(f"/api/docs/{doc}/pages/1/tutor").json()["messages"] == []
    res = client.post(f"/api/docs/{doc}/pages/1/tutor", json={"question": "Why does tourism matter?", "step": 0})
    assert res.status_code == 200
    body = res.json()
    assert len(body["messages"]) == 2
    assert body["messages"][0]["role"] == "user"
    assert "8.46 crore" in body["answer"]["content"]

    assert len(client.get(f"/api/docs/{doc}/pages/1/tutor").json()["messages"]) == 2
    assert client.get("/api/stats").json()["totals"]["questions_asked"] == 1

    assert client.delete(f"/api/docs/{doc}/pages/1/tutor").status_code == 204
    assert client.get(f"/api/docs/{doc}/pages/1/tutor").json()["messages"] == []


def test_quiz_generate_cache_attempt_and_stats(client, monkeypatch):
    doc = _add_doc(client)
    calls = []

    def fake_gen(*a, **k):
        calls.append(1)
        return tutor.Quiz(
            title="Page 1 Check",
            questions=[
                tutor.QuizQuestion(
                    q="Tourism share of GDP?",
                    options=["3%", "5.22%", "7%", "9%"],
                    correct=1,
                    explanation="It is 5.22%.",
                    exam_tag="prelims",
                )
            ],
        )

    monkeypatch.setattr(tutor, "generate_quiz", fake_gen)
    assert client.get(f"/api/docs/{doc}/pages/1/quiz?mode=quick").json()["status"] == "empty"

    created = client.post(f"/api/docs/{doc}/pages/1/quiz", json={"mode": "quick"}).json()
    assert created["status"] == "ready"
    assert len(calls) == 1

    # Cached on second call without refresh
    cached = client.post(f"/api/docs/{doc}/pages/1/quiz", json={"mode": "quick"}).json()
    assert cached["title"] == "Page 1 Check"
    assert len(calls) == 1

    # Refresh regenerates
    client.post(f"/api/docs/{doc}/pages/1/quiz", json={"mode": "quick", "refresh": True})
    assert len(calls) == 2

    # Record attempt
    attempt = client.post(f"/api/docs/{doc}/pages/1/quiz/attempt", json={"score": 1, "total": 1})
    assert attempt.status_code == 200
    stats = attempt.json()["stats"]
    assert stats["totals"]["quizzes_taken"] == 1
    assert stats["totals"]["avg_quiz_pct"] == 100
    assert stats["streak"] >= 1


def test_cards_from_lecture_and_no_duplicates(client):
    doc = _add_doc(client)
    _wait_ready(client, doc, page=1, mode="quick")

    first = client.post(f"/api/docs/{doc}/pages/1/cards/from-lecture", json={"mode": "quick"})
    assert first.status_code == 200
    assert first.json()["added"] == 2
    assert first.json()["skipped"] == 0

    second = client.post(f"/api/docs/{doc}/pages/1/cards/from-lecture", json={"mode": "quick"})
    assert second.status_code == 200
    assert second.json()["added"] == 0
    assert second.json()["skipped"] == 2


def test_transcript_include_all_has_cards_highlights_and_tutor_qa(client, monkeypatch):
    doc = _add_doc(client)
    _wait_ready(client, doc, page=1, mode="quick")
    client.post(f"/api/docs/{doc}/pages/1/highlights", json={"boxes": [[0.1, 0.1, 0.5, 0.2]], "text": "Key highlight line"})
    client.post(f"/api/docs/{doc}/pages/1/cards/from-lecture", json={"mode": "quick"})
    monkeypatch.setattr(tutor, "ask_tutor", lambda *a, **k: "Remember 5.22% for Prelims.")
    client.post(f"/api/docs/{doc}/pages/1/tutor", json={"question": "Any Prelims tip?"})

    md = client.get(f"/api/docs/{doc}/transcript?mode=quick&include=all").text
    assert "## Saved Highlights" in md
    assert "Key highlight line" in md
    assert "## Saved Flashcards" in md
    assert "## Tutor Q&A Log" in md
    assert "Remember 5.22% for Prelims." in md


def test_run_free_refuses_paid_models_before_running(tmp_path):
    img = tmp_path / "page.png"
    img.write_bytes(b"png")
    with pytest.raises(engines.EngineError, match="free model"):
        engines.run_free("opencode", img, "hi", model="openai/gpt-5.6-luna")
    with pytest.raises(engines.EngineError, match="free model"):
        engines.run_free("openrouter", img, "hi", model="anthropic/claude-sonnet-4")
    with pytest.raises(engines.EngineError, match="not one of the free NVIDIA"):
        engines.run_free("nvidia", img, "hi", model="meta/llama-3.3-70b-instruct")


# ------------------------------------------------- lecture length and position
def test_lecture_progress_counts_length_and_position(client):
    doc = _add_doc(client)
    _wait_ready(client, doc, page=1, mode="quick")
    state = client.post(f"/api/docs/{doc}/watch", json={"page": 1, "step": 0, "mode": "quick"}).json()
    assert all(s["duration"] > 0 for s in state["steps"])  # tiny fake mp3s fall back to the word estimate
    assert state["steps"][0]["exact_duration"] is False
    p = state["progress"]
    assert p["total_pages"] == 3 and p["current_page"] == 1 and p["elapsed_seconds"] == 0
    assert p["estimated_total_seconds"] > 0 and p["remaining_seconds"] == p["estimated_total_seconds"]

    # Move to step 1: the first step's length is now behind the student.
    later = client.post(f"/api/docs/{doc}/watch", json={"page": 1, "step": 1, "mode": "quick"}).json()["progress"]
    assert later["elapsed_seconds"] == pytest.approx(state["steps"][0]["duration"], abs=0.2)
    assert 0 < later["pct"] < 100

    full = client.get(f"/api/docs/{doc}/progress?mode=quick").json()
    assert [pg["page"] for pg in full["pages"]] == [1, 2, 3]
    assert full["pages"][0]["status"] == "ready" and full["pages"][0]["steps"] == 2
    assert client.get(f"/api/docs/{doc}").json()["progress"]["mode"] == "quick"


def test_real_recordings_give_exact_lengths(tmp_path):
    out = tmp_path / "a.mp3"
    out.write_bytes(b"x" * 32_000)  # 2 s at 128 kbit/s
    assert server._step_seconds(out, "ignored words") == (2.0, True)
    assert server._step_seconds(tmp_path / "missing.mp3", "one two three four five")[1] is False
