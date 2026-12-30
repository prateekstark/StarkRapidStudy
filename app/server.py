"""The web app. It only answers this computer."""
from __future__ import annotations

import argparse
import fcntl
import logging
import os
import re
import secrets
import shutil
import socket
import sys
import tempfile
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from . import engines, render, srs, study, tutor, voice
from .clips import crop, select, starkstudy
from .lecture import unsupported_numbers
from .lines import Box, find_lines
from .prepare import Focus, Preparer
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
MAX_UPLOAD = 500 * 1024 * 1024
LOCAL = {"127.0.0.1", "localhost"}
FOREVER = {"Cache-Control": "private, max-age=31536000, immutable"}


class Settings(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    first: int | None = Field(None, ge=1)
    last: int | None = Field(None, ge=1)
    engine: str | None = None
    model: str | None = Field(None, max_length=120)
    voice: Literal["heart", "michael"] | None = None
    effort: Literal["low", "medium", "high"] | None = None
    mode: Literal["quick", "full"] | None = None


class Build(BaseModel):
    mode: Literal["quick", "full"] | None = None


class Watch(BaseModel):
    page: int = Field(ge=1)
    step: int = Field(0, ge=0)
    mode: Literal["quick", "full"]


def _inside_page(box: Box) -> Box:
    left, top, right, bottom = box
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("The area is not on the page.")
    return box


Area = Annotated[Box, AfterValidator(_inside_page)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class Selection(BaseModel):
    area: Area


class NewHighlight(BaseModel):
    boxes: list[Area] = Field(min_length=1, max_length=400)
    text: Annotated[str, Field(max_length=20000)] = ""


class NewCard(BaseModel):
    boxes: list[Area] = Field(min_length=1, max_length=400)
    q: Question
    a: Text = ""
    tag: Literal["prelims", "mains", "both", "none"] = "none"
    picture: Area | None = None  # the part of the page to keep as an image


class CardText(BaseModel):
    q: Question
    a: Text


class Graded(BaseModel):
    grade: srs.Grade


class TutorQuestion(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    step: int | None = Field(None, ge=0)


class QuizRequest(BaseModel):
    mode: Literal["quick", "full"] | None = None
    refresh: bool = False


class QuizAttempt(BaseModel):
    score: int = Field(ge=0)
    total: int = Field(ge=1)


class BulkCards(BaseModel):
    mode: Literal["quick", "full"] | None = None
    steps: list[Annotated[int, Field(ge=0)]] | None = None  # only these steps; all of them when left out


class Recalled(BaseModel):
    total: int = Field(ge=1, le=2000)


class Preferences(BaseModel):
    new_per_day: int = Field(ge=0, le=500)


def now_ms() -> int:
    return int(time.time() * 1000)


def _step_seconds(doc_path: Path, text: str) -> tuple[float, bool]:
    """Duration of a step in seconds, and whether it came from a real 128k MP3."""
    if doc_path.exists():
        size = doc_path.stat().st_size
        if size > 1000:  # anything smaller is not a real recording
            # app/voice.py encodes speech with ffmpeg -b:a 128k (16,000 bytes/sec).
            return round(size / 16_000, 1), True
    words = len(text.split())
    # Kokoro at natural 1.0x speed is roughly ~147 wpm (~2.45 words/sec).
    return round(max(1.0, words / 2.45), 1), False


def _lecture_progress(store: Store, doc: dict, mode: str, *, include_pages: bool = False) -> dict:
    """Total lecture length, present position, and remaining time."""
    first, last = doc["first"], doc["last"]
    total_pages = max(0, last - first + 1)
    voice_id = doc.get("voice") or "heart"
    cur_page = min(last, max(first, doc["page"]))
    cur_step = max(0, doc["step"])

    prepared = {n: p for n, p in store.lectures(doc["id"], mode)}
    prepared_seconds = 0.0
    elapsed_seconds = 0.0
    exact_all = True
    content_prepared = 0
    skipped_pages = 0
    unprepared_before = 0  # pages before the current one with no lecture yet
    pages_out = []

    for n in range(first, last + 1):
        p = prepared.get(n)
        if not p:
            if n < cur_page:
                unprepared_before += 1
            if include_pages:
                pages_out.append({"page": n, "status": "unprepared", "steps": 0, "seconds": 0.0, "exact": False})
            continue
        if p.skip:
            skipped_pages += 1
            if include_pages:
                pages_out.append({"page": n, "title": p.title, "status": "skipped", "steps": 0, "seconds": 0.0, "exact": True})
            continue
        content_prepared += 1
        page_sec = 0.0
        page_exact = True
        for idx, s in enumerate(p.steps):
            key = voice.key(s.narration, voice_id)
            sec, is_exact = _step_seconds(store.audio(doc["id"], key), s.narration)
            page_sec += sec
            if not is_exact:
                page_exact = False
                exact_all = False
            if n < cur_page or (n == cur_page and idx < cur_step):
                elapsed_seconds += sec
        prepared_seconds += page_sec
        if include_pages:
            pages_out.append({
                "page": n, "title": p.title, "status": "ready",
                "steps": len(p.steps), "seconds": round(page_sec, 1), "exact": page_exact,
            })

    unprepared = max(0, total_pages - content_prepared - skipped_pages)
    avg_page = (prepared_seconds / content_prepared) if content_prepared > 0 else 0.0
    est_total = prepared_seconds + (unprepared * avg_page)
    elapsed_seconds += unprepared_before * avg_page  # pages skipped past still count as passed
    is_complete = unprepared == 0
    remaining = max(0.0, est_total - elapsed_seconds)
    pct = round(100 * elapsed_seconds / est_total) if est_total > 0 else 0
    out = {
        "mode": mode,
        "first": first,
        "last": last,
        "total_pages": total_pages,
        "prepared_pages": content_prepared,
        "skipped_pages": skipped_pages,
        "unprepared_pages": unprepared,
        "current_page": cur_page,
        "current_step": cur_step,
        "prepared_seconds": round(prepared_seconds, 1),
        "estimated_total_seconds": round(est_total, 1),
        "elapsed_seconds": round(elapsed_seconds, 1),
        "remaining_seconds": round(remaining, 1),
        "pct": min(100, pct),
        "exact": exact_all and is_complete and content_prepared > 0,
        "complete": is_complete,
    }
    if include_pages:
        out["pages"] = pages_out
    return out


def create_app(data: Path, port: int = 8460) -> FastAPI:
    store = Store(data)
    preparer = Preparer(store)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        preparer.start()
        yield
        preparer.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.preparer = store, preparer
    app.state.port, app.state.data = port, data

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        """Other web sites open in the same browser must not reach the app."""
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        if urlsplit(f"//{host}").hostname not in LOCAL or (origin and urlsplit(origin).netloc != host):
            return JSONResponse({"detail": "Open the app at its own address."}, 403)
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(render.PDFError)
    async def pdf_error(_: Request, exc: render.PDFError):
        return JSONResponse({"detail": str(exc)}, 422)

    def need(doc: str) -> dict:
        found = store.document(doc)
        if not found:
            raise HTTPException(404, "This document is no longer here.")
        return found

    def public(doc: dict) -> dict:
        here = store.lecture(doc["id"], doc["page"], doc["mode"])
        prepared = store.prepared_counts(doc["id"])
        build = store.build(doc["id"])
        total = doc["last"] - doc["first"] + 1
        # Completion comes from the lectures actually stored, so it is kept across restarts by construction.
        completion = {pace: {"done": prepared.get(pace, 0), "total": total,
                             "pct": round(100 * prepared.get(pace, 0) / total) if total else 0}
                      for pace in ("quick", "full")}
        return {**doc, "started": bool(doc["started"]), "studied": len(store.studied(doc["id"])),
                "page_title": here[0].title if here else "", "finished": store.finished(doc["id"]),
                "trouble": preparer.trouble_for(doc["id"]),
                "prepared": prepared, "completion": completion,
                "progress": _lecture_progress(store, doc, doc["mode"]),
                "build": {**build, "done": prepared.get(build["mode"], 0), "total": total,
                          "working": preparer.working_on(doc["id"])} if build else None,
                "cards": len(store.cards(doc["id"])), "due": len(store.queue(doc["id"], now_ms()))}

    def need_page(doc: str, page: int) -> dict:
        found = need(doc)
        if not 1 <= page <= found["pages"]:
            raise HTTPException(404, "This page does not exist.")
        return found

    def need_card(card: str) -> dict:
        found = store.card(card)
        if not found:
            raise HTTPException(404, "This card is no longer here.")
        return found

    @app.get("/api/health")
    def health():
        """A cheap answer, for the page to poll after asking for a restart."""
        return {"ok": True}

    @app.get("/api/stats")
    def stats():
        """Daily voyage log, streak, and study totals."""
        return store.stats(now_ms())

    @app.post("/api/restart")
    def restart():
        """Replace this process with a fresh one, so new code is picked up.

        Engine subprocesses are stopped first; pages already stored stay stored,
        and a build in progress resumes from its first missing page.
        """
        def do_restart():
            engines.stop_all()
            logging.getLogger("rapidstudy").info("restarting to pick up new code")
            sys.stdout.flush()
            sys.stderr.flush()
            data = str(app.state.data.resolve())  # before the chdir, so a relative --data still means the same place
            os.chdir(ROOT)  # so that "-m app.server" finds the app package, wherever this was started from
            os.execv(sys.executable, [sys.executable, "-m", "app.server",
                                      "--port", str(app.state.port), "--data", data])

        threading.Timer(0.4, do_restart).start()  # answer first, then go
        return {"status": "restarting"}

    @app.get("/api/alive")
    def alive():
        """Lets the desktop app and a second start tell this server from another program on the port."""
        return {"app": "StarkRapidStudy"}

    @app.get("/api/engines")
    def list_engines():
        out = []
        for k, e in engines.ENGINES.items():
            models = engines.opencode_models() if k == "opencode" else list(e.models)
            default_model = e.default_model or (models[0] if k == "opencode" and models else "")
            if default_model and default_model not in models:
                models = [default_model, *models]
            elif default_model in models:  # the default leads the list
                models = [default_model, *[m for m in models if m != default_model]]
            out.append({
                "id": k, "label": e.label, "installed": e.installed, "default": k == engines.DEFAULT,
                "host": e.host, "note": e.note, "default_model": default_model,
                "models": [{"id": m, "label": engines.model_label(m) if m else "Account default"} for m in models],
            })
        return out

    @app.get("/api/voices")
    def list_voices():
        return [{"id": k, "label": voice.LABELS[k]} for k in voice.VOICES]

    @app.get("/api/docs")
    def documents():
        return [public(d) for d in store.documents()]

    @app.post("/api/docs", status_code=201)
    def upload(file: UploadFile):
        fd, name = tempfile.mkstemp(suffix=".pdf", dir=store.root)
        temp = Path(name)
        try:
            with os.fdopen(fd, "wb") as out:
                shutil.copyfileobj(file.file, out, 1024 * 1024)
            if temp.stat().st_size > MAX_UPLOAD:
                raise HTTPException(413, "This PDF is larger than 500 MB.")
            with temp.open("rb") as f:
                if b"%PDF-" not in f.read(1024):
                    raise HTTPException(422, "This file is not a PDF.")
            pages = render.page_count(temp)
            title = Path(re.sub(r"[\x00-\x1f]", "", file.filename or "")).name.removesuffix(".pdf").strip()
            return public(store.add(temp, title[:200] or "Untitled", pages, engines.DEFAULT))
        finally:
            temp.unlink(missing_ok=True)

    @app.get("/api/docs/{doc}")
    def document(doc: str):
        return public(need(doc))

    @app.patch("/api/docs/{doc}")
    def change(doc: str, settings: Settings):
        now = need(doc)
        changes = settings.model_dump(exclude_none=True)
        merged = {**now, **changes}
        if not merged["first"] <= merged["last"] <= now["pages"]:
            raise HTTPException(422, f"Choose pages between 1 and {now['pages']}, first page first.")
        if merged["engine"] not in engines.ENGINES:
            raise HTTPException(422, "This engine is not known.")
        if "engine" in changes and "model" not in changes:
            changes["model"] = engines.ENGINES[merged["engine"]].default_model
            merged["model"] = changes["model"]
        try:
            merged["model"] = engines.check_model(merged["engine"], merged.get("model") or "")
        except engines.EngineError as exc:
            raise HTTPException(422, str(exc)) from exc
        changes["model"] = merged["model"]
        if not merged["first"] <= now["page"] <= merged["last"]:
            changes |= {"page": merged["first"], "step": 0}
        if changes:
            store.update(doc, **changes)
        if "engine" in changes or settings.model_fields_set & {"model", "voice", "effort"}:
            preparer.retry(doc)
        return public(store.document(doc))

    @app.delete("/api/docs/{doc}", status_code=204)
    def remove(doc: str):
        need(doc)
        preparer.forget(doc)
        store.remove(doc)

    @app.get("/api/docs/{doc}/pages/{page}.png")
    def page_image(doc: str, page: int):
        need_page(doc, page)
        return FileResponse(render.render_page(store.pdf(doc), page, store.image(doc, page)), headers=FOREVER)

    @app.get("/api/docs/{doc}/audio/{key}.mp3")
    def audio(doc: str, key: str):
        need(doc)
        path = store.audio(doc, key)
        if not re.fullmatch(r"[0-9a-f]{20}", key) or not path.exists():
            raise HTTPException(404, "This recording is not ready.")
        return FileResponse(path, media_type="audio/mpeg", headers=FOREVER)

    @app.post("/api/docs/{doc}/watch")
    def watch(doc: str, at: Watch):
        """Say where the student is. Answers with what is ready, and gets the rest prepared."""
        found = need(doc)
        if not found["first"] <= at.page <= found["last"]:
            raise HTTPException(404, "This page is not part of the lesson.")
        store.update(doc, page=at.page, step=at.step, mode=at.mode, started=1, opened=time.time())
        preparer.watch(Focus(doc, at.page, at.step, at.mode))
        ready = store.lecture(doc, at.page, at.mode)
        if not ready:
            return preparer.status(doc, at.page, at.mode)
        lecture, engine = ready
        if lecture.skip:
            return {"status": "skipped", "title": lecture.title}
        lines = store.lines(doc, at.page) or []
        boxes = {l.id: l.box for l in lines}
        steps = []
        for step in lecture.steps:
            key = voice.key(step.narration, found.get("voice") or "heart")
            audio_path = store.audio(doc, key)
            duration, exact_dur = _step_seconds(audio_path, step.narration)
            steps.append({
                **step.model_dump(exclude={"line_ids"}),
                "text": " ".join(l.text for l in lines if l.id in set(step.line_ids)),
                "boxes": [boxes[i] for i in step.line_ids if i in boxes],
                "doubtful": unsupported_numbers(step, lines),
                "audio": f"/api/docs/{doc}/audio/{key}.mp3" if audio_path.exists() else None,
                "duration": duration,
                "exact_duration": exact_dur,
            })
        return {"status": "ready", "title": lecture.title, "engine": engine, "steps": steps,
                "progress": _lecture_progress(store, store.document(doc), at.mode),
                "voice_trouble": preparer.voice_trouble}

    @app.get("/api/docs/{doc}/progress")
    def doc_progress(doc: str, mode: Literal["quick", "full"] | None = None):
        """Total lecture length, current position, remaining time, and per-page breakdown."""
        found = need(doc)
        progress = _lecture_progress(store, found, mode or found["mode"], include_pages=True)
        studied = store.studied(doc)
        for page in progress["pages"]:
            page["studied"] = page["page"] in studied
        return progress

    # ------------------------------------------------- quick ways through a PDF
    @app.post("/api/docs/{doc}/pages/{page}/studied", status_code=204)
    def studied(doc: str, page: int):
        need_page(doc, page)
        store.mark_studied(doc, page)

    @app.get("/api/docs/{doc}/sheet")
    def cheat_sheet(doc: str):
        """Every fact worth remembering, page by page."""
        found = need(doc)
        return {"name": found["name"], "first": found["first"], "last": found["last"], "pages": study.sheet(store, found)}

    @app.get("/api/docs/{doc}/recall")
    def recall(doc: str, first: int | None = None, last: int | None = None):
        """Questions that came with the lectures, to answer from memory."""
        found = need(doc)
        return {"name": found["name"], "first": found["first"], "last": found["last"], "page": found["page"],
                "studied": sorted(store.studied(doc)),
                "items": study.recall(store, found, first or found["first"], last or found["last"])}

    @app.post("/api/docs/{doc}/recall", status_code=204)
    def recalled(doc: str, round_: Recalled):
        need(doc)
        store.log_activity(cards=round_.total)

    @app.get("/api/search")
    def search(q: Annotated[str, Query(max_length=200)]):
        return study.search(store, q)

    @app.get("/api/preferences")
    def preferences():
        return {"new_per_day": store.new_per_day()}

    @app.patch("/api/preferences")
    def set_preferences(wanted: Preferences):
        store.set_new_per_day(wanted.new_per_day)
        return preferences()

    @app.post("/api/docs/{doc}/retry", status_code=204)
    def retry(doc: str):
        need(doc)
        preparer.retry(doc)

    @app.post("/api/docs/{doc}/build")
    def build(doc: str, want: Build | None = None):
        """Build the whole chosen range in the background. Pages already stored are kept, the rest follow one by one."""
        found = need(doc)
        store.start_build(doc, (want.mode if want else None) or found["mode"])
        preparer.wake()
        return public(store.document(doc))

    @app.delete("/api/docs/{doc}/build", status_code=204)
    def unbuild(doc: str):
        need(doc)
        store.stop_build(doc)
        preparer.wake()

    @app.get("/api/docs/{doc}/transcript")
    def transcript(doc: str, mode: Literal["quick", "full"] | None = None, include: Literal["notes", "all"] = "notes"):
        """The lectures made so far as one readable notes file, in page order."""
        found = need(doc)
        pace = mode or found["mode"]
        pages = [(n, p) for n, p in store.lectures(doc, pace) if not p.skip]
        if not pages:
            raise HTTPException(422, f"No pages are prepared in {pace} pace yet.")
        tags = {"prelims": "Prelims", "mains": "Mains", "both": "Prelims and Mains"}
        lines = [f"# {found['name']} — notes", "",
                 f"Pages {found['first']}–{found['last']} · {pace} pace · "
                 f"{len(pages)} of {found['last'] - found['first'] + 1} pages prepared. "
                 "Written by an AI teacher; check important facts against the PDF.", ""]
        for number, page in pages:
            lines += [f"## Page {number}: {page.title}", ""]
            for i, step in enumerate(page.steps, 1):
                tag = f" [{tags[step.exam_tag]}]" if step.exam_tag in tags else ""
                lines += [f"### {i}. {step.heading}{tag}", "", step.narration, ""]
                if step.key_facts:
                    lines += [*(f"- {fact}" for fact in step.key_facts), ""]
                if step.background:
                    lines += [f"> Not in the PDF: {step.background}", ""]
                lines += [f"**Card:** {step.card.q}", f"_{step.card.a}_", ""]
        if include == "all":
            doc_highlights = store.highlights(doc)
            if doc_highlights:
                lines += ["## Saved Highlights", ""]
                for h_item in doc_highlights:
                    lines.append(f"- **p.{h_item['page']}:** {h_item['text'] or '(image clip)'}")
                lines.append("")
            doc_cards = store.cards(doc)
            if doc_cards:
                lines += ["## Saved Flashcards", ""]
                for c_item in doc_cards:
                    tag = f" [{tags[c_item['tag']]}]" if c_item["tag"] in tags else ""
                    lines += [f"- **p.{c_item['page']}{tag} — {c_item['q']}**", f"  {c_item['a'] or '(picture card)'}"]
                lines.append("")
            doc_qa = store.tutor_messages(doc)
            if doc_qa:
                lines += ["## Tutor Q&A Log", ""]
                for msg in doc_qa:
                    who = "Student" if msg["role"] == "user" else "Tutor"
                    lines += [f"- **p.{msg['page']} ({who}):** {msg['content']}"]
                lines.append("")
        text = "\n".join(lines)
        suffix = "study-guide" if include == "all" else f"{pace}-notes"
        return Response(text, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{doc}-{suffix}.md"'})

    # ------------------------------------------------- tutor Q&A and quizzes
    def _ensure_page_lines(doc: str, page: int):
        image = render.render_page(store.pdf(doc), page, store.image(doc, page))
        lines = store.lines(doc, page)
        if lines is None:
            lines = find_lines(store.pdf(doc), page, image)
            store.save_lines(doc, page, lines)
        return image, lines

    @app.get("/api/docs/{doc}/pages/{page}/tutor")
    def get_tutor(doc: str, page: int):
        need_page(doc, page)
        return {"messages": store.tutor_messages(doc, page)}

    @app.post("/api/docs/{doc}/pages/{page}/tutor")
    def post_tutor(doc: str, page: int, body: TutorQuestion):
        found = need_page(doc, page)
        image, lines = _ensure_page_lines(doc, page)
        history = store.tutor_messages(doc, page)
        step_context = ""
        if body.step is not None:
            ready = store.lecture(doc, page, found["mode"])
            if ready and 0 <= body.step < len(ready[0].steps):
                s = ready[0].steps[body.step]
                step_context = f"Heading: {s.heading}\nExplanation: {s.narration}"
        try:
            reply = tutor.ask_tutor(
                found["engine"],
                image,
                lines,
                body.question,
                history=history,
                step_context=step_context,
                model=found.get("model") or "",
                effort=found.get("effort") or "medium",
            )
        except engines.EngineError as exc:
            status = 429 if exc.kind == "limit" else 503 if exc.kind in ("offline", "missing") else 422
            raise HTTPException(status, str(exc)) from exc
        user_msg = store.add_tutor_message(doc, page, "user", body.question)
        tutor_msg = store.add_tutor_message(doc, page, "assistant", reply)
        store.log_activity(questions=1)
        return {"user": user_msg, "answer": tutor_msg, "messages": store.tutor_messages(doc, page)}

    @app.delete("/api/docs/{doc}/pages/{page}/tutor", status_code=204)
    def clear_tutor(doc: str, page: int):
        need_page(doc, page)
        store.clear_tutor_messages(doc, page)

    @app.get("/api/docs/{doc}/pages/{page}/quiz")
    def get_quiz(doc: str, page: int, mode: Literal["quick", "full"] | None = None):
        found = need_page(doc, page)
        pace = mode or found["mode"]
        saved_quiz = store.quiz(doc, page, pace)
        if not saved_quiz:
            return {"status": "empty"}
        q_obj, engine = saved_quiz
        return {"status": "ready", "engine": engine, "mode": pace, **q_obj.model_dump()}

    @app.post("/api/docs/{doc}/pages/{page}/quiz")
    def post_quiz(doc: str, page: int, body: QuizRequest | None = None):
        found = need_page(doc, page)
        pace = (body.mode if body else None) or found["mode"]
        refresh = bool(body and body.refresh)
        if not refresh:
            saved_quiz = store.quiz(doc, page, pace)
            if saved_quiz:
                q_obj, engine = saved_quiz
                return {"status": "ready", "engine": engine, "mode": pace, **q_obj.model_dump()}
        image, lines = _ensure_page_lines(doc, page)
        try:
            q_obj = tutor.generate_quiz(
                found["engine"],
                image,
                lines,
                mode=pace,
                model=found.get("model") or "",
                effort=found.get("effort") or "medium",
            )
        except engines.EngineError as exc:
            status = 429 if exc.kind == "limit" else 503 if exc.kind in ("offline", "missing") else 422
            raise HTTPException(status, str(exc)) from exc
        except tutor.QuizError as exc:
            raise HTTPException(422, str(exc)) from exc
        store.save_quiz(doc, page, pace, found["engine"], q_obj)
        return {"status": "ready", "engine": found["engine"], "mode": pace, **q_obj.model_dump()}

    @app.post("/api/docs/{doc}/pages/{page}/quiz/attempt")
    def post_quiz_attempt(doc: str, page: int, body: QuizAttempt):
        need_page(doc, page)
        if body.score > body.total:
            raise HTTPException(422, "Score cannot exceed total questions.")
        attempt = store.save_quiz_attempt(doc, page, body.score, body.total)
        store.log_activity(quizzes=1)
        return {"attempt": attempt, "stats": store.stats(now_ms())}

    @app.post("/api/docs/{doc}/pages/{page}/cards/from-lecture")
    def cards_from_lecture(doc: str, page: int, body: BulkCards | None = None):
        found = need_page(doc, page)
        pace = (body.mode if body else None) or found["mode"]
        ready = store.lecture(doc, page, pace)
        if not ready or ready[0].skip or not ready[0].steps:
            raise HTTPException(422, "Prepare this page's lecture first to save all its cards.")
        lines = store.lines(doc, page) or []
        boxes_map = {l.id: l.box for l in lines}
        existing_qs = {c["q"].strip().lower() for c in store.cards(doc, page)}
        added, skipped = [], 0
        for number, step in enumerate(ready[0].steps):
            if body and body.steps is not None and number not in body.steps:
                continue
            q_text = step.card.q.strip()
            if not q_text or q_text.lower() in existing_qs:
                skipped += 1
                continue
            step_boxes = [boxes_map[i] for i in step.line_ids if i in boxes_map] or [(0.05, 0.05, 0.95, 0.15)]
            cid = secrets.token_hex(8)
            card = store.add_card(cid, doc, page, step_boxes, q_text, step.card.a.strip(), step.exam_tag, False)
            existing_qs.add(q_text.lower())
            added.append(card)
        return {"added": len(added), "skipped": skipped, "cards": added}

    # ------------------------------------------------- highlights and cards
    @app.get("/api/docs/{doc}/pages/{page}/marks")
    def marks(doc: str, page: int):
        need_page(doc, page)
        return {"highlights": store.highlights(doc, page), "cards": store.cards(doc, page)}

    @app.post("/api/docs/{doc}/pages/{page}/select")
    def select_area(doc: str, page: int, at: Selection):
        """The lines inside an area the student drew, or the area itself when it holds no text."""
        need_page(doc, page)
        boxes, text = select(store.lines(doc, page) or [], at.area)
        return {"boxes": boxes, "text": text}

    @app.post("/api/docs/{doc}/pages/{page}/highlights", status_code=201)
    def add_highlight(doc: str, page: int, new: NewHighlight):
        need_page(doc, page)
        return store.add_highlight(doc, page, new.boxes, new.text)

    @app.delete("/api/highlights/{highlight}", status_code=204)
    def remove_highlight(highlight: str):
        store.remove_highlight(highlight)

    @app.post("/api/docs/{doc}/pages/{page}/cards", status_code=201)
    def add_card(doc: str, page: int, new: NewCard):
        need_page(doc, page)
        card = secrets.token_hex(8)
        if new.picture:
            image = render.render_page(store.pdf(doc), page, store.image(doc, page))
            crop(image, new.picture, store.picture(doc, card))
        return store.add_card(card, doc, page, new.boxes, new.q, new.a, new.tag, bool(new.picture))

    @app.patch("/api/cards/{card}")
    def edit_card(card: str, text: CardText):
        need_card(card)
        store.edit_card(card, text.q, text.a)
        return store.card(card)

    @app.delete("/api/cards/{card}", status_code=204)
    def remove_card(card: str):
        store.remove_card(need_card(card))

    @app.get("/api/cards/{card}/picture.png")
    def card_picture(card: str):
        path = store.picture(need_card(card)["doc"], card)
        if not path.exists():
            raise HTTPException(404, "This card has no picture.")
        return FileResponse(path, headers=FOREVER)

    @app.get("/api/revision")
    def revision(doc: str | None = None):
        """Everything kept for revision, and the cards that are due now."""
        if doc:
            need(doc)
        now = now_ms()
        due = [{**c, "waits": [srs.grade(c["srs"], g, now)["due"] - now for g in (0, 1, 2, 3)]}
               for c in store.queue(doc, now)]
        return {"due": due, "new_per_day": store.new_per_day(), "cards": store.cards(doc), "highlights": store.highlights(doc),
                "docs": {d["id"]: {"name": d["name"], "first": d["first"], "last": d["last"]} for d in store.documents()}}

    @app.post("/api/cards/{card}/grade")
    def grade(card: str, how: Graded):
        found = need_card(card)
        store.schedule(card, srs.grade(found["srs"], how.grade, now_ms()))
        store.log_activity(cards=1)
        return store.card(card)

    @app.get("/api/export/starkstudy")
    def export(subject: Literal["GS1", "GS2", "GS3", "GS4", "Essay"], doc: str | None = None):
        """Text cards in the form StarkStudy reads from content/incoming."""
        names = {d["id"]: d["name"] for d in store.documents()}
        deck = starkstudy(store.cards(doc), names, subject)
        if not deck["cards"]:
            raise HTTPException(422, "There are no cards with a written answer to export.")
        return JSONResponse(deck, headers={"Content-Disposition": 'attachment; filename="rapidstudy-cards.json"'})

    app.mount("/", StaticFiles(directory=ROOT / "web", html=True))
    return app


def free_port(first: int) -> int:
    for port in range(first, first + 20):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise SystemExit(f"Ports {first} to {first + 19} are all in use.")


def claim(data: Path):
    """The open lock file if no other server uses this data, else None.

    Two servers on the same data would both prepare the same pages, and use up the teacher's limit twice.
    The file holds the port of the server, for the desktop app and for a second start.
    """
    data.mkdir(parents=True, exist_ok=True)
    lock = open(data / "server.lock", "a+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    lock.truncate(0)
    return lock


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Turn a PDF into a lecture.")
    parser.add_argument("--port", type=int, default=8460)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--open", action="store_true", help="open the app in the browser")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("phonemizer").setLevel(logging.ERROR)  # warns about word counts on every sentence
    lock = claim(args.data)
    if not lock:
        url = f"http://127.0.0.1:{(args.data / 'server.lock').read_text().strip()}"
        print(f"\n  StarkRapidStudy is already running at {url}\n", flush=True)
        if args.open:
            webbrowser.open(url)
        return
    port = free_port(args.port)
    lock.write(str(port))
    lock.flush()
    url = f"http://127.0.0.1:{port}"
    print(f"\n  StarkRapidStudy is running at {url}\n  Press Ctrl+C to stop.\n", flush=True)
    if args.open:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.run(create_app(args.data, port=port), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
