"""The web app. It only answers this computer."""
from __future__ import annotations

import argparse
import logging
import os
import re
import secrets
import shutil
import socket
import tempfile
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from . import engines, render, srs, voice
from .clips import crop, select, starkstudy
from .lecture import unsupported_numbers
from .lines import Box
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


def now_ms() -> int:
    return int(time.time() * 1000)


def create_app(data: Path) -> FastAPI:
    store = Store(data)
    preparer = Preparer(store)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        preparer.start()
        yield
        preparer.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.preparer = store, preparer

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
        prepared = store.prepared_counts(doc["id"])
        build = store.build(doc["id"])
        total = doc["last"] - doc["first"] + 1
        # Completion comes from the lectures actually stored, so it is kept across restarts by construction.
        completion = {pace: {"done": prepared.get(pace, 0), "total": total,
                             "pct": round(100 * prepared.get(pace, 0) / total) if total else 0}
                      for pace in ("quick", "full")}
        return {**doc, "started": bool(doc["started"]), "finished": store.finished(doc["id"]),
                "prepared": prepared, "completion": completion,
                "build": {**build, "done": prepared.get(build["mode"], 0), "total": total,
                          "working": preparer.working_on(doc["id"])} if build else None,
                "cards": len(store.cards(doc["id"])), "due": store.due(now_ms()).get(doc["id"], 0)}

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
            steps.append({
                **step.model_dump(exclude={"line_ids"}),
                "text": " ".join(l.text for l in lines if l.id in set(step.line_ids)),
                "boxes": [boxes[i] for i in step.line_ids if i in boxes],
                "doubtful": unsupported_numbers(step, lines),
                "audio": f"/api/docs/{doc}/audio/{key}.mp3" if store.audio(doc, key).exists() else None,
            })
        return {"status": "ready", "title": lecture.title, "engine": engine, "steps": steps,
                "voice_trouble": preparer.voice_trouble}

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
    def transcript(doc: str, mode: Literal["quick", "full"] | None = None):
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
        text = "\n".join(lines)
        return Response(text, media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{doc}-{pace}-notes.md"'})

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
               for c in store.cards(doc, due=now)]
        return {"due": due, "cards": store.cards(doc), "highlights": store.highlights(doc),
                "docs": {d["id"]: {"name": d["name"], "first": d["first"], "last": d["last"]} for d in store.documents()}}

    @app.post("/api/cards/{card}/grade")
    def grade(card: str, how: Graded):
        found = need_card(card)
        store.schedule(card, srs.grade(found["srs"], how.grade, now_ms()))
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
    port = free_port(args.port)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  StarkRapidStudy is running at {url}\n  Press Ctrl+C to stop.\n", flush=True)
    if args.open:
        threading.Timer(1, webbrowser.open, [url]).start()
    uvicorn.run(create_app(args.data), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
