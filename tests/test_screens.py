"""Opens the screens in a real browser and uses them. The other tests never run the JavaScript.

A page beside the app holds it in a frame, does what a student would do, and writes down what it saw.
"""
import html
import json
import re
import shutil
import socket
import subprocess
import threading
import time

import pytest
import uvicorn
from starlette.responses import HTMLResponse
from starlette.routing import Route
from test_app import PDF

from app import engines, lecture, prepare, server, tutor, voice
from app.lines import Line

CHROME = next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
pytestmark = pytest.mark.skipif(not CHROME, reason="needs Chrome")

CHECK = """<!doctype html><body><iframe id="app" style="width:1400px;height:800px"></iframe><script>
const frame = document.getElementById("app"), problems = [], seen = [];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const $ = (s) => frame.contentDocument.querySelector(s), $$ = (s) => [...frame.contentDocument.querySelectorAll(s)];
const text = (s) => $(s)?.innerText.trim() ?? null;
const key = (k, more) => frame.contentDocument.body.dispatchEvent(new frame.contentWindow.KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...more }));
const click = (label, within = "body") => { const b = $$(`${within} :is(button, a, summary, label)`).find((e) => e.textContent.trim().startsWith(label)); if (!b) throw new Error(`no button ${label}`); b.click(); };
async function until(test, what) { for (let i = 0; i < 300; i++) { if (test()) return; await wait(100); } throw new Error(`never happened: ${what}`); }
async function go(hash) {
  if (!frame.contentWindow.watched) {
    frame.src = "/"; await new Promise((r) => { frame.onload = r; });
    const w = frame.contentWindow; w.watched = true;
    w.addEventListener("error", (e) => problems.push(String(e.message))); w.addEventListener("unhandledrejection", (e) => problems.push(String(e.reason)));
    w.console.error = (...a) => problems.push(a.map(String).join(" "));
  }
  frame.contentWindow.location.hash = hash; await wait(700);
}
(async () => { try { %s } catch (e) { problems.push(`check: ${e.message}`); }
  document.body.textContent = "RESULT" + JSON.stringify({ seen, problems }) + "END"; })();
</script>"""


def step(n, page):
    return lecture.Step(heading=f"Step {n} of page {page}", line_ids=[n], narration=f"Words about point {n}. And more of it.", background="", exam_tag="prelims",
                        key_facts=[f"Point {n} is worth {n}0% of it"], card=lecture.Card(q=f"What is point {n} on page {page}?", a=f"{n}0%"))


@pytest.fixture
def browser(monkeypatch, tmp_path):
    def silent(*a, **k):
        raise voice.VoiceError("no voice in tests")  # captions then follow a clock

    monkeypatch.setattr(voice, "speak", silent)
    monkeypatch.setattr(engines, "explain", lambda *a, **k: pytest.fail("a teacher was asked"))
    monkeypatch.setattr(prepare, "find_lines", lambda *a: [])
    monkeypatch.setattr(tutor, "ask_tutor", lambda *a, **k: "Because of the rain.")
    app = server.create_app(tmp_path)
    store = app.state.store
    (tmp_path / "in.pdf").write_bytes(PDF)
    doc = store.add(tmp_path / "in.pdf", "Notes", 5, "codex")["id"]
    store.update(doc, last=3, started=1)
    for page in (1, 2, 3):
        store.save_lines(doc, page, [Line(id=n, text=f"line {n}", box=(0.1, 0.2 * n, 0.5, 0.2 * n + 0.1), source="ocr") for n in (1, 2, 3)])
        store.save_lecture(doc, page, "quick", "codex", lecture.Page(title=f"Title {page}", skip=False, steps=[step(n, page) for n in (1, 2, 3)]))
    script = {}
    app.router.routes.insert(0, Route("/check", lambda request: HTMLResponse(CHECK % script["js"])))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    running = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.05)

    def use(js, budget=60000):
        script["js"] = js.replace("DOC", doc)
        dom = subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={tmp_path / 'chrome'}", "--window-size=1440,860",
                              f"--virtual-time-budget={budget}", "--dump-dom", f"http://127.0.0.1:{port}/check"], capture_output=True, text=True, timeout=120).stdout
        found = re.search(r"RESULT(.*?)END", dom, re.S)
        assert found, f"the check did not finish: {dom[-600:]}"
        result = json.loads(html.unescape(found[1]))
        assert result["problems"] == []
        return result["seen"]

    use.store, use.doc = store, doc
    yield use
    running.should_exit = True
    thread.join(timeout=10)


def test_every_screen_opens(browser):
    seen = browser("""for (const hash of ["#/", "#/play/DOC", "#/read/DOC", "#/setup/DOC", "#/sheet/DOC", "#/test/DOC", "#/revise", "#/revise/DOC"]) {
        await go(hash); seen.push(text(".read-step h2") ?? text("h1")); }""")
    assert seen == ["The Captain's Library", "Step 1 of page 1", "Step 1 of page 1", "Notes", "Cheat sheet", "Test me", "Treasure Chest", "Notes"]


@pytest.mark.parametrize("theme, title", [("night", "Library"), ("paper", "Library"), ("voyage", "The Captain's Library")])
def test_themes(browser, theme, title):
    assert browser(f"""await go("#/"); click({json.dumps({"night": "Night", "paper": "Light", "voyage": "Voyage"}[theme])}, ".nav"); await wait(900);
        seen.push(frame.contentDocument.documentElement.dataset.theme, text("h1"));""") == [theme, title]


def test_listening_goes_on_by_itself_and_counts_the_page(browser):
    seen = browser("""await go("#/play/DOC"); await until(() => text(".board h1") === "Step 1 of page 2", "page two"); seen.push(text(".titles strong"));""")
    assert seen == ["Title 2"]
    assert browser.store.studied(browser.doc) == {1}


def test_reading_moves_the_light_with_the_text(browser):
    seen = browser("""await go("#/read/DOC");
        const at = () => [$$(".read-step").findIndex((e) => e.classList.contains("now")), $$(".spots g").findIndex((e) => e.classList.contains("now"))];
        seen.push(at()); key("ArrowRight"); await wait(900); seen.push(at()); key(" "); await wait(2500); seen.push(at());
        key(" "); await wait(900); seen.push(text(".titles strong")); key("v"); await wait(500); seen.push($(".player").classList.contains("reading"));""")
    assert seen == [[0, 0], [1, 1], [2, 2], "Title 2", False]
    assert 1 in browser.store.studied(browser.doc)


def test_what_is_missed_in_a_test_becomes_a_card(browser):
    seen = browser("""await go("#/test/DOC/2/2"); seen.push(text("h1"));
        for (const answer of ["1", "2", "2"]) { key(" "); await wait(200); key(answer); await wait(200); }
        await wait(800); seen.push(text("h1")); await go("#/revise"); seen.push(text(".lead")); click("Start revising"); await wait(200);
        seen.push(text("h1")); key(" "); await wait(200); key("3"); await wait(700); seen.push(text(".lead"));""")
    assert seen == ["What is point 1 on page 2?", "You knew 2 of 3", "1 card is waiting.", "What is point 1 on page 2?", "You revised 1 card."]


def test_figures_can_be_hidden_and_shown_one_by_one(browser):
    seen = browser("""await go("#/sheet/DOC"); seen.push(text(".head p"), $$("button.figure").length); click("Hide figures"); await wait(200); seen.push($$("button.figure").length);
        $("button.figure").click(); seen.push(text(".figure.shown"), $$("button.figure").length);""")
    assert seen == ["Notes: 9 facts from 3 pages", 0, 18, "1", 17]


def test_search_opens_the_step(browser):
    seen = browser("""await go("#/"); key("k", { ctrlKey: true }); await wait(200); const box = $(".finder input"); box.value = "point 3"; box.dispatchEvent(new Event("input"));
        await until(() => $(".finder a"), "a result"); seen.push(text(".finder a strong")); $(".finder a").click(); await wait(900); seen.push(text(".board h1"));""")
    assert seen == ["Step 3 of page 1", "Step 3 of page 1"]


def test_highlight_card_question_and_page_list(browser):
    seen = browser("""await go("#/play/DOC"); key(" "); key("h"); await wait(500); key("c"); await wait(500); seen.push(text(".keep"));
        click("Ask", ".board-tabs"); await wait(400); click("Give an example", ".asking"); await until(() => $(".msg.assistant"), "an answer");
        seen.push(text(".msg.assistant").split("\\n")[0], $(".asking textarea").disabled); key("p"); await wait(500); seen.push($$(".map-list li").length);
        $$(".map-list button")[2].click(); await wait(900); seen.push(text(".titles strong"));""")
    assert [re.sub(r"\s+", " ", str(s)) for s in seen] == ["Highlighted Card kept", "Because of the rain.", "False", "3", "Title 3"]


def test_exam_questions(browser, monkeypatch):
    question = {"q": "Which?", "options": ["a", "b", "c", "d"], "correct": 1, "explanation": "It is b.", "exam_tag": "prelims"}
    monkeypatch.setattr(tutor, "generate_quiz", lambda *a, **k: tutor.Quiz(title="Quiz", questions=[question]))
    seen = browser("""await go("#/play/DOC"); key(" "); click("Test", ".board-tabs"); await wait(400); click("Write questions"); await until(() => $(".option"), "questions");
        click("A. a"); await wait(100); seen.push($(".quiz > div button").disabled); click("Check answers"); await wait(400); seen.push(text(".option.right"), text(".option.wrong"));""")
    assert seen == [False, "B. b (right answer)", "A. a (your answer)"]


def test_a_teacher_at_its_limit_can_be_changed(browser, monkeypatch):
    asked = []

    def explain(engine, *a, **k):
        asked.append(engine)
        if engine == "codex":
            raise engines.EngineError("usage limit", "limit")
        return lecture.Page(title="From another teacher", skip=False, steps=[step(1, 4)])

    monkeypatch.setattr(engines, "explain", explain)
    monkeypatch.setattr(prepare, "find_lines", lambda *a: [Line(id=1, text="line", box=(0.1, 0.1, 0.5, 0.2), source="ocr")])
    monkeypatch.setattr(engines.Engine, "installed", True)
    browser.store.update(browser.doc, last=4)
    seen = browser("""await go("#/play/DOC/4"); await until(() => /busy or has reached/.test(text(".board h1") ?? ""), "trouble"); seen.push(/tries again by itself/.test(text(".state p")));
        click("Use Claude", ".state"); await until(() => text(".titles strong") === "From another teacher", "the other teacher");""")
    assert seen == [True]
    assert asked == ["codex", "claude"]
