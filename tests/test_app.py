"""The whole app with a pretend teacher and a pretend voice."""
import io
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import engines, lecture, prepare, render, server, voice
from app.lines import Line

def make_pdf(pages):
    out, sheets = io.BytesIO(), [Image.new("RGB", (200, 100), "white") for _ in range(pages)]
    sheets[0].save(out, "PDF", save_all=True, append_images=sheets[1:])
    return out.getvalue()


PDF = make_pdf(5)


def page_about(text, skip=False):
    step = {"heading": text, "line_ids": [1], "narration": f"About {text}", "background": "", "exam_tag": "none",
            "key_facts": ["99 things"], "card": {"q": "?", "a": "!"}}
    return lecture.Page(title=text, skip=skip, steps=[] if skip else [lecture.Step(**step)])


class World:
    def __init__(self):
        self.asked, self.problem, self.skip, self.silent = [], None, set(), False

    def explain(self, engine, image, lines, mode="full", model="", effort="medium"):
        page = int(image.stem)
        self.asked.append((engine, page, mode))
        if self.problem and engine == self.problem[0]:
            raise self.problem[1]
        return page_about(f"page {page}", skip=page in self.skip)

    def speak(self, text, out, **kw):  # the lecture voice arrives as kw["voice"]
        if self.silent:
            raise voice.VoiceError("no voice here")
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(b"mp3")


@pytest.fixture
def world(monkeypatch):
    w = World()
    monkeypatch.setattr(engines, "explain", w.explain)
    monkeypatch.setattr(voice, "speak", w.speak)
    monkeypatch.setattr(prepare, "find_lines", lambda pdf, page, image: [Line(id=1, text="7 things", box=(0, 0, 1, 1), source="ocr")])
    return w


@pytest.fixture
def client(world, tmp_path):
    with TestClient(server.create_app(tmp_path), base_url="http://127.0.0.1:8460") as c:
        yield c


def add(client, name="Notes.pdf"):
    reply = client.post("/api/docs", files={"file": (name, PDF)})
    assert reply.status_code == 201, reply.text
    return reply.json()


def until(client, doc, test, page=1, step=0, mode="quick"):
    end = time.time() + 8
    while time.time() < end:
        state = client.post(f"/api/docs/{doc}/watch", json={"page": page, "step": step, "mode": mode}).json()
        if test(state):
            return state
        time.sleep(0.03)
    pytest.fail(f"never happened, last state: {state}")


def voiced(state):
    return state["status"] == "ready" and all(s["audio"] for s in state["steps"])


def test_new_document_uses_chatgpt(client):
    doc = add(client)
    assert (doc["name"], doc["pages"], doc["first"], doc["last"], doc["engine"]) == ("Notes", 5, 1, 5, "codex")


def test_page_is_explained_recorded_and_two_pages_are_prepared_ahead(client, world):
    doc = add(client)["id"]
    state = until(client, doc, voiced)
    assert state["steps"][0]["boxes"] == [[0, 0, 1, 1]]
    assert state["steps"][0]["doubtful"] == ["99"]
    assert client.get(state["steps"][0]["audio"]).content == b"mp3"
    time.sleep(0.5)
    assert world.asked == [("codex", 1, "quick"), ("codex", 2, "quick"), ("codex", 3, "quick")]


def test_skipped_pages_do_not_count_as_prepared(client, world):
    world.skip = {1, 2}
    doc = add(client)["id"]
    assert until(client, doc, lambda s: s["status"] == "skipped")["title"] == "page 1"
    time.sleep(0.6)
    assert [p for _, p, _ in world.asked] == [1, 2, 3, 4, 5]


def test_finished_pages_survive_a_restart_and_are_not_asked_again(client, world, tmp_path):
    doc = add(client)["id"]
    until(client, doc, voiced, page=4)
    until(client, doc, voiced, page=5)
    asked = len(world.asked)
    with TestClient(server.create_app(tmp_path), base_url="http://localhost:8460") as again:
        kept = again.get(f"/api/docs/{doc}").json()
        assert (kept["page"], kept["started"], kept["finished"]) == (5, True, 2)
        until(again, doc, voiced, page=4)
    assert len(world.asked) == asked


def test_a_limit_stops_the_engine_until_another_one_is_chosen(client, world):
    world.problem = ("codex", engines.EngineError("usage limit", "limit"))
    doc = add(client)["id"]
    state = until(client, doc, lambda s: s["status"] == "trouble")
    assert (state["kind"], state["engine"]) == ("limit", "codex")
    time.sleep(0.3)
    assert len(world.asked) == 1, "the app must not keep asking by itself"
    assert client.patch(f"/api/docs/{doc}", json={"engine": "claude"}).status_code == 200
    assert until(client, doc, voiced)["engine"] == "claude"


def test_try_again_after_trouble(client, world):
    world.problem = ("codex", engines.EngineError("offline", "offline"))
    doc = add(client)["id"]
    until(client, doc, lambda s: s["status"] == "trouble")
    world.problem = None
    client.post(f"/api/docs/{doc}/retry")
    until(client, doc, voiced)


def test_unexpected_errors_do_not_show_internals(client, world):
    world.problem = ("codex", RuntimeError("secret detail"))
    doc = add(client)["id"]
    assert "secret" not in until(client, doc, lambda s: s["status"] == "trouble")["message"]


def test_lesson_still_works_without_a_voice(client, world):
    world.silent = True
    doc = add(client)["id"]
    state = until(client, doc, lambda s: s.get("voice_trouble"))
    assert state["steps"] and state["voice_trouble"] == "no voice here"


def test_pace_is_prepared_separately(client, world):
    doc = add(client)["id"]
    until(client, doc, voiced, page=5)
    until(client, doc, voiced, page=5, mode="full")
    assert world.asked == [("codex", 5, "quick"), ("codex", 5, "full")]


def test_range_is_checked_and_moves_the_place(client):
    doc = add(client)["id"]
    assert client.patch(f"/api/docs/{doc}", json={"first": 3, "last": 9}).status_code == 422
    assert client.patch(f"/api/docs/{doc}", json={"first": 4, "last": 2}).status_code == 422
    assert client.patch(f"/api/docs/{doc}", json={"engine": "other"}).status_code == 422
    assert client.patch(f"/api/docs/{doc}", json={"first": 3}).json()["page"] == 3
    assert client.post(f"/api/docs/{doc}/watch", json={"page": 1, "mode": "quick"}).status_code == 404


def test_remove_deletes_the_files(client, tmp_path):
    doc = add(client)["id"]
    until(client, doc, voiced)
    assert client.delete(f"/api/docs/{doc}").status_code == 204
    assert client.get(f"/api/docs/{doc}").status_code == 404
    time.sleep(0.4)
    assert list((tmp_path / "docs").iterdir()) == []


def test_files_that_are_not_pdfs_are_refused(client, tmp_path):
    assert client.post("/api/docs", files={"file": ("a.pdf", b"hello")}).status_code == 422
    assert client.post("/api/docs", files={"file": ("a.pdf", b"%PDF-1.4 broken")}).status_code == 422
    assert not list(tmp_path.glob("*.pdf"))


def test_other_web_sites_cannot_use_the_app(client):
    assert client.get("/api/docs", headers={"host": "evil.example"}).status_code == 403
    assert client.post("/api/docs", files={"file": ("a.pdf", PDF)}, headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/docs", headers={"origin": "http://127.0.0.1:8460"}).status_code == 200


def test_page_images(client):
    doc = add(client)["id"]
    assert client.get(f"/api/docs/{doc}/pages/1.png").headers["content-type"] == "image/png"
    assert client.get(f"/api/docs/{doc}/pages/6.png").status_code == 404


def test_broken_pdf_error_is_a_pdf_error(tmp_path):
    with pytest.raises(render.PDFError):
        render.page_count(tmp_path / "missing.pdf")


# ---------------------------------------------------------- highlights and cards
BOX = [0.1, 0.1, 0.5, 0.2]


def clip(client, doc, page=1, **more):
    reply = client.post(f"/api/docs/{doc}/pages/{page}/cards", json={"boxes": [BOX], "q": "Why?", "a": "Because.", **more})
    assert reply.status_code == 201, reply.text
    return reply.json()


def test_highlight_is_kept_until_removed(client):
    doc = add(client)["id"]
    made = client.post(f"/api/docs/{doc}/pages/2/highlights", json={"boxes": [BOX], "text": "words"}).json()
    marks = client.get(f"/api/docs/{doc}/pages/2/marks").json()
    assert [(h["id"], h["boxes"], h["text"]) for h in marks["highlights"]] == [(made["id"], [BOX], "words")]
    assert client.get(f"/api/docs/{doc}/pages/1/marks").json()["highlights"] == []
    client.delete(f"/api/highlights/{made['id']}")
    assert client.get("/api/revision").json()["highlights"] == []


def test_selection_snaps_to_lines_or_keeps_the_area(client, world):
    doc = add(client)["id"]
    path = f"/api/docs/{doc}/pages/1/select"
    assert client.post(path, json={"area": BOX}).json() == {"boxes": [BOX], "text": ""}
    until(client, doc, voiced)
    assert client.post(path, json={"area": [0, 0, 1, 1]}).json() == {"boxes": [[0, 0, 1, 1]], "text": "7 things"}


@pytest.mark.parametrize("area", [[0.5, 0.1, 0.1, 0.2], [0, 0, 1.2, 1], [-0.1, 0, 1, 1], [0, 0, 0, 0]])
def test_areas_off_the_page_are_refused(client, area):
    doc = add(client)["id"]
    assert client.post(f"/api/docs/{doc}/pages/1/select", json={"area": area}).status_code == 422


def test_new_card_is_due_and_leaves_after_a_grade(client):
    doc = add(client)["id"]
    card = clip(client, doc)["id"]
    assert client.get(f"/api/docs/{doc}").json()["due"] == 1
    day = 86_400_000
    assert client.get("/api/revision").json()["due"][0]["waits"] == [600_000, day, day, 3 * day]
    graded = client.post(f"/api/cards/{card}/grade", json={"grade": 2}).json()
    assert graded["srs"]["ivl"] == 1
    state = client.get("/api/revision").json()
    assert (len(state["due"]), len(state["cards"])) == (0, 1)
    assert client.post(f"/api/cards/{card}/grade", json={"grade": 4}).status_code == 422


def test_card_can_be_edited_and_needs_a_question(client):
    card = clip(client, add(client)["id"])["id"]
    assert client.patch(f"/api/cards/{card}", json={"q": "New?", "a": "Yes"}).json()["q"] == "New?"
    assert client.patch(f"/api/cards/{card}", json={"q": "  ", "a": "Yes"}).status_code == 422


def test_picture_of_an_area_is_cut_out_and_deleted_with_its_card(client, tmp_path):
    doc = add(client)["id"]
    card = clip(client, doc, picture=BOX, a="")["id"]
    picture = Image.open(io.BytesIO(client.get(f"/api/cards/{card}/picture.png").content))
    page = Image.open(io.BytesIO(client.get(f"/api/docs/{doc}/pages/1.png").content))
    assert picture.width == pytest.approx(page.width * 0.4, abs=2)
    assert picture.height == pytest.approx(page.height * 0.1, abs=2)
    client.delete(f"/api/cards/{card}")
    assert client.get(f"/api/cards/{card}/picture.png").status_code == 404
    assert not list((tmp_path / "docs" / doc / "clips").iterdir())


def test_cards_go_with_their_document(client):
    doc = add(client)["id"]
    clip(client, doc)
    client.delete(f"/api/docs/{doc}")
    assert client.get("/api/revision").json()["cards"] == []


def test_export_for_starkstudy_leaves_out_cards_without_a_written_answer(client):
    doc = add(client)["id"]
    assert client.get("/api/export/starkstudy?subject=GS3").status_code == 422
    kept = clip(client, doc, page=2, tag="prelims")["id"]
    clip(client, doc, picture=BOX, a="")
    deck = client.get("/api/export/starkstudy?subject=GS3").json()
    assert deck == {
        "folders": [{"id": f"rs-{doc}", "name": "Notes", "parentId": None, "subject": "GS3"}],
        "cards": [{"id": f"rs-{kept}", "folderId": f"rs-{doc}", "q": "Why?", "a": "Because.", "note": "Notes, page 2", "tag": "Prelims"}],
    }
    assert client.get("/api/export/starkstudy?subject=GS9").status_code == 422


# ------------------------------------------------------- models, notes, progress
def test_engines_list_only_free_models_for_the_free_engines(client):
    engines_by_id = {e["id"]: e for e in client.get("/api/engines").json()}
    assert engines_by_id["opencode"]["installed"]
    for model in engines_by_id["opencode"]["models"]:
        assert engines._free_opencode_model(model["id"]), model
    for model in engines_by_id["openrouter"]["models"]:
        assert model["id"].endswith(":free")
    for model in engines_by_id["nvidia"]["models"]:
        assert model["id"] in engines.NVIDIA_MODELS, model
    assert engines_by_id["opencode"]["default_model"].endswith("-free")
    assert engines_by_id["nvidia"]["default_model"] == engines.NVIDIA_MODELS[0]
    assert "sonnet" in [m["id"] for m in engines_by_id["claude"]["models"]]


def test_a_paid_model_cannot_be_saved_but_a_free_one_can(client):
    doc = add(client)["id"]
    assert client.patch(f"/api/docs/{doc}", json={"engine": "opencode", "model": "openai/gpt-5.6-luna"}).status_code == 422
    assert client.patch(f"/api/docs/{doc}", json={"engine": "openrouter", "model": "google/gemini-3.5-flash"}).status_code == 422
    saved = client.patch(f"/api/docs/{doc}", json={"engine": "opencode", "model": "opencode/deepseek-v4.1-flash-free"}).json()
    assert saved["model"] == "opencode/deepseek-v4.1-flash-free"
    # Changing teacher without a model falls back to that teacher's free default.
    switched = client.patch(f"/api/docs/{doc}", json={"engine": "openrouter"}).json()
    assert switched["model"].endswith(":free")
    # NVIDIA accepts only its listed vision models, and defaults to Super VL.
    assert client.patch(f"/api/docs/{doc}", json={"engine": "nvidia", "model": "nvidia/nemotron-3-ultra-550b-a55b"}).status_code == 422
    assert client.patch(f"/api/docs/{doc}", json={"engine": "nvidia"}).json()["model"] == engines.NVIDIA_MODELS[0]


def test_document_can_be_renamed(client):
    doc = add(client)["id"]
    assert client.patch(f"/api/docs/{doc}", json={"name": "  Monsoon notes  "}).json()["name"] == "Monsoon notes"
    assert client.patch(f"/api/docs/{doc}", json={"name": "   "}).status_code == 422


def test_prepared_counts_and_transcript(client):
    doc = add(client)["id"]
    assert client.get(f"/api/docs/{doc}/transcript").status_code == 422
    until(client, doc, voiced, page=2)
    for _ in range(160):  # the pages ahead are rendered and explained in the background
        if client.get(f"/api/docs/{doc}").json()["prepared"]["quick"] >= 2:
            break
        time.sleep(0.05)
    assert client.get(f"/api/docs/{doc}").json()["prepared"]["quick"] >= 2
    reply = client.get(f"/api/docs/{doc}/transcript?mode=quick")
    assert reply.status_code == 200, reply.text
    assert "## Page 2: page 2" in reply.text and "About page 2" in reply.text and "99 things" in reply.text


def test_changing_the_model_retries_a_failed_teacher(client, world):
    world.problem = ("codex", engines.EngineError("usage limit", "limit"))
    doc = add(client)["id"]
    until(client, doc, lambda s: s["status"] == "trouble")
    world.problem = None
    assert client.patch(f"/api/docs/{doc}", json={"model": "gpt-test"}).status_code == 200
    until(client, doc, voiced)


def test_a_database_from_before_models_still_opens(tmp_path):
    import sqlite3

    db = sqlite3.connect(tmp_path / "study.db")
    db.execute("""CREATE TABLE documents (id TEXT PRIMARY KEY, name TEXT NOT NULL, pages INTEGER NOT NULL,
        first INTEGER NOT NULL, last INTEGER NOT NULL, engine TEXT NOT NULL, mode TEXT NOT NULL,
        page INTEGER NOT NULL, step INTEGER NOT NULL DEFAULT 0, started INTEGER NOT NULL DEFAULT 0,
        created REAL NOT NULL, opened REAL NOT NULL)""")
    db.execute("INSERT INTO documents VALUES ('abc','Old notes',3,1,3,'codex','quick',2,0,1,1,1)")
    db.commit(); db.close()
    from app.store import Store
    store = Store(tmp_path)
    assert store.document("abc")["model"] == ""
    assert (store.document("abc")["voice"], store.document("abc")["effort"]) == ("heart", "medium")
    store.update("abc", model="opencode/muse-ember-1.1-free")
    assert store.document("abc")["model"].endswith("-free")


# ------------------------------------------------- whole-lecture builds and kept status
def _until_doc(client, doc, test, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        state = client.get(f"/api/docs/{doc}").json()
        if test(state):
            return state
        time.sleep(0.05)
    pytest.fail(f"never happened, last state: {state}")


def test_completion_status_is_shown_from_upload_and_kept(client):
    doc = add(client)
    assert doc["completion"] == {"quick": {"done": 0, "total": 5, "pct": 0}, "full": {"done": 0, "total": 5, "pct": 0}}
    until(client, doc["id"], voiced, page=1)
    kept = _until_doc(client, doc["id"], lambda s: s["completion"]["quick"]["done"] >= 1)
    assert kept["completion"]["quick"]["pct"] >= 20


def test_completion_status_survives_a_restart(client, tmp_path):
    doc = add(client)["id"]
    until(client, doc, voiced, page=3)
    with TestClient(server.create_app(tmp_path), base_url="http://localhost:8460") as again:
        kept = again.get(f"/api/docs/{doc}").json()
        assert kept["completion"]["quick"]["done"] >= 1


def test_build_all_prepares_and_voices_every_page(client):
    doc = add(client)["id"]
    started = client.post(f"/api/docs/{doc}/build", json={"mode": "quick"}).json()
    assert started["build"]["mode"] == "quick" and started["build"]["total"] == 5
    done = _until_doc(client, doc, lambda s: s["completion"]["quick"]["done"] == 5 and s["build"] is None)
    assert done["completion"]["quick"]["pct"] == 100
    assert voiced(until(client, doc, lambda s: s["status"] == "ready", page=5))


def test_build_resumes_after_a_restart(client, world, tmp_path):
    world.problem = ("codex", engines.EngineError("usage limit", "limit"))
    doc = add(client)["id"]
    client.post(f"/api/docs/{doc}/build", json={"mode": "quick"})
    _until_doc(client, doc, lambda s: s["build"] is not None)  # the request is stored even though the teacher is busy
    world.problem = None
    with TestClient(server.create_app(tmp_path), base_url="http://localhost:8460") as again:
        _until_doc(again, doc, lambda s: s["completion"]["quick"]["done"] == 5 and s["build"] is None)


def test_cancelling_a_build_keeps_made_pages_and_stops_the_rest(client, world):
    world.problem = ("codex", engines.EngineError("usage limit", "limit"))
    doc = add(client)["id"]
    client.post(f"/api/docs/{doc}/build", json={"mode": "quick"})
    for _ in range(100):
        if client.post(f"/api/docs/{doc}/watch", json={"page": 1, "mode": "quick"}).json().get("status") == "trouble":
            break
        time.sleep(0.05)
    assert client.delete(f"/api/docs/{doc}/build").status_code == 204
    world.problem = None
    asked = len(world.asked)
    time.sleep(0.6)
    assert len(world.asked) == asked
    assert client.get(f"/api/docs/{doc}").json()["build"] is None


def test_opencode_default_model_is_muse_ember_free(client):
    listed = {e["id"]: e for e in client.get("/api/engines").json()}
    assert listed["opencode"]["default_model"] == "opencode/muse-ember-1.1-free"
    assert listed["opencode"]["models"][0]["id"] == "opencode/muse-ember-1.1-free"
    doc = add(client)["id"]
    assert client.patch(f"/api/docs/{doc}", json={"engine": "opencode"}).json()["model"] == "opencode/muse-ember-1.1-free"


def test_build_finishes_without_a_voice_too(client, world):
    world.silent = True
    doc = add(client)["id"]
    client.post(f"/api/docs/{doc}/build", json={"mode": "quick"})
    done = _until_doc(client, doc, lambda s: s["build"] is None and s["completion"]["quick"]["done"] == 5)
    assert done["completion"]["quick"]["pct"] == 100


def test_voice_and_effort_are_kept_per_document(client):
    doc = add(client)
    assert (doc["voice"], doc["effort"]) == ("heart", "medium")
    assert client.patch(f"/api/docs/{doc['id']}", json={"voice": "other"}).status_code == 422
    assert client.patch(f"/api/docs/{doc['id']}", json={"effort": "turbo"}).status_code == 422
    saved = client.patch(f"/api/docs/{doc['id']}", json={"voice": "michael", "effort": "low"}).json()
    assert (saved["voice"], saved["effort"]) == ("michael", "low")
    voices = client.get("/api/voices").json()
    assert [v["id"] for v in voices] == ["heart", "michael"]


def test_recordings_use_the_documents_voice(client):
    doc = add(client)["id"]
    client.patch(f"/api/docs/{doc}", json={"voice": "michael"})
    state = until(client, doc, voiced)
    assert state["steps"][0]["audio"].endswith(f"/{voice.key('About page 1', 'michael')}.mp3")


def test_the_library_can_see_why_explaining_stopped(client, world):
    assert add(client)["trouble"] is None
    world.problem = ("codex", engines.EngineError("usage limit", "limit"))
    doc = add(client)["id"]
    state = until(client, doc, lambda s: s["status"] == "trouble")
    listed = client.get(f"/api/docs/{doc}").json()
    assert listed["trouble"]["kind"] == "limit"
    assert listed["trouble"]["page"] == state["page"]
    assert "usage limit" in listed["trouble"]["message"]


# ------------------------------------------------------- health and restart
def test_health_answers_without_touching_the_database(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_the_restart_button_replaces_the_server_process(client, monkeypatch):
    calls = []

    class FakeTimer:
        def __init__(self, interval, fn):
            self.fn = fn

        def start(self):
            self.fn()

    monkeypatch.setattr(server.threading, "Timer", FakeTimer)
    monkeypatch.setattr(server.os, "chdir", lambda path: calls.append(("chdir", path)))
    monkeypatch.setattr(server.os, "execv", lambda path, argv: calls.append(("execv", path, argv)))
    monkeypatch.setattr(engines, "stop_all", lambda: calls.append("stopped"))
    reply = client.post("/api/restart")
    assert reply.status_code == 200 and reply.json() == {"status": "restarting"}
    assert calls[0] == "stopped"  # engine subprocesses outlive the process; they go first
    assert calls[1] == ("chdir", server.ROOT)
    assert calls[2][0] == "execv"
    argv = calls[2][2]
    assert argv[:3] == [server.sys.executable, "-m", "app.server"]
    assert argv[argv.index("--port") + 1] == "8460"
    assert argv[argv.index("--data") + 1] == str(client.app.state.data.resolve())
