"""Prepares pages in the background: the one being watched, then the two after it.

One thread reads and explains pages, another records speech, so the next page is
explained while this one is still being recorded.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass

from . import engines, lecture, render, voice
from .lines import find_lines
from .store import Store

log = logging.getLogger("rapidstudy")
AHEAD = 2
# These end by themselves, so work goes on without the student after so many seconds.
RETRY = {"limit": 30 * 60, "offline": 60}


@dataclass(frozen=True)
class Focus:
    doc: str
    page: int
    step: int
    mode: str


class Preparer:
    def __init__(self, store: Store):
        self.store = store
        self.change = threading.Condition()
        self.focus: Focus | None = None
        self.working: tuple[str, int, str, str, float] | None = None  # doc, page, mode, stage, since
        self.trouble: dict[str, dict] = {}  # for each document, why explaining stopped
        self.voice_trouble = ""
        self.stopping = False
        self.threads = [threading.Thread(target=self._loop, args=(work,), daemon=True)
                        for work in (self._explain_next, self._speak_next)]

    def start(self) -> None:
        for thread in self.threads:
            thread.start()

    def stop(self) -> None:
        with self.change:
            self.stopping = True
            self.change.notify_all()
        engines.stop_all()
        for thread in self.threads:
            thread.join(timeout=2)  # a long recording may still run: it ends with the app

    def watch(self, focus: Focus) -> None:
        with self.change:
            if focus != self.focus:
                self.focus = focus
                self.change.notify_all()

    def wake(self) -> None:
        with self.change:
            self.change.notify_all()

    def retry(self, doc: str) -> None:
        """Forget what went wrong, after the engine was changed or the student asks to try again."""
        with self.change:
            self.trouble.pop(doc, None)
            self.voice_trouble = ""
            self.change.notify_all()

    def forget(self, doc: str) -> None:
        with self.change:
            self.trouble.pop(doc, None)
            if self.focus and self.focus.doc == doc:
                self.focus = None

    def _busy(self) -> dict | None:
        if not self.working:
            return None
        doc, page, mode, stage, since = self.working
        return {"doc": doc, "page": page, "mode": mode, "stage": stage, "seconds": round(time.time() - since)}

    def working_on(self, doc: str) -> dict | None:
        """What the worker is doing for this document right now, if anything (for progress displays)."""
        with self.change:
            busy = self._busy()
            return busy if busy and busy["doc"] == doc else None

    def trouble_for(self, doc: str) -> dict | None:
        """Why explaining stopped for this document, if it has (so the library can say so, not just freeze)."""
        with self.change:
            return self._trouble(doc)

    def _trouble(self, doc: str) -> dict | None:
        found = self.trouble.get(doc)
        if not found:
            return None
        again = found["again"]
        return {**{k: v for k, v in found.items() if k != "again"},
                "retry_in": max(0, round(again - time.time())) if again else None}

    def status(self, doc: str, page: int, mode: str) -> dict:
        """What is happening with a page that has no lecture yet — including when the worker is busy elsewhere."""
        with self.change:
            busy = self._busy()
            if busy and (busy["doc"], busy["page"], busy["mode"]) == (doc, page, mode):
                return {"status": "working", "stage": busy["stage"], "seconds": busy["seconds"], "busy": busy}
            if doc in self.trouble:
                return {"status": "trouble", **self._trouble(doc), "busy": busy}
            return {"status": "waiting", "busy": busy}

    # ------------------------------------------------------------ background
    def _loop(self, work) -> None:
        while not self.stopping:
            try:
                if work():
                    continue
            except Exception:
                log.exception("Background work failed")
            with self.change:
                # The wait also ends by itself, so a missed signal only costs a moment.
                self.change.wait(timeout=2)

    def _wanted(self, focus: Focus) -> list[int]:
        """The watched page and the next ones that are worth explaining."""
        doc = self.store.document(focus.doc)
        pages: list[int] = []
        for page in range(focus.page, (doc["last"] if doc else 0) + 1):
            found = self.store.lecture(focus.doc, page, focus.mode)
            if not (found and found[0].skip):
                pages.append(page)
            if len(pages) > AHEAD:
                break
        return pages

    def _set_working(self, *job) -> None:
        with self.change:
            self.working = (*job, time.time()) if job else None

    def _clean_up(self, doc: str) -> None:
        """Work that was going on while a document was removed may have written files again."""
        if not self.store.document(doc):
            self.store.remove(doc)

    def _first_missing(self, doc: str, mode: str) -> int | None:
        """The first page of the chosen range with no lecture stored yet."""
        row = self.store.document(doc)
        if not row:
            return None
        return next((p for p in range(row["first"], row["last"] + 1)
                     if not self.store.lecture(doc, p, mode)), None)

    def _next_job(self) -> tuple[str, int, str] | None:
        """What to explain next: the watched pages first, then whole-lecture builds."""
        with self.change:
            now = time.time()
            for doc in [d for d, t in self.trouble.items() if t["again"] and t["again"] <= now]:
                log.info("trying again doc=%s", doc)
                del self.trouble[doc]
        focus = self.focus
        if focus and focus.doc not in self.trouble:
            page = next((p for p in self._wanted(focus)
                         if not self.store.lecture(focus.doc, p, focus.mode)), None)
            if page is not None:
                return focus.doc, page, focus.mode
        for doc, mode in self.store.builds():
            if doc in self.trouble:
                continue
            page = self._first_missing(doc, mode)
            if page is not None:
                return doc, page, mode
            # Every page is explained. The build is only done once its recordings
            # are stored too, so a finished build can be watched at any time.
            if self.voice_trouble or not self._audio_missing(doc, mode, self._voice_of(doc)):
                self.store.stop_build(doc)
        return None

    def _voice_of(self, doc: str) -> str:
        row = self.store.document(doc)
        return (row.get("voice") if row else None) or "heart"

    def _audio_missing(self, doc: str, mode: str, voice_id: str) -> bool:
        return any(not self.store.audio(doc, voice.key(step.narration, voice_id)).exists()
                   for _, page in self.store.lectures(doc, mode) for step in page.steps)

    def _explain_next(self) -> bool:
        job = self._next_job()
        if job is None:
            return False
        doc, page, mode = job
        try:
            self._explain(doc, page, mode)
        except Exception as exc:
            if not self.store.document(doc):
                return True  # the document was removed meanwhile
            known = isinstance(exc, (engines.EngineError, lecture.LectureError, render.PDFError))
            if not known:
                log.exception("Page %s could not be explained", page)
            log.warning("explaining stopped doc=%s page=%s mode=%s: %s", doc, page, mode, exc)
            kind = getattr(exc, "kind", "failed")
            with self.change:
                self.trouble[doc] = {
                    "kind": kind, "page": page, "again": time.time() + RETRY[kind] if kind in RETRY else None,
                    "engine": (self.store.document(doc) or {}).get("engine", ""),
                    "message": str(exc) if known else "Something went wrong in the app. The terminal shows the details.",
                }
        finally:
            self._set_working()
            self._clean_up(doc)
        with self.change:
            self.change.notify_all()
        return True

    def _explain(self, doc: str, page: int, mode: str) -> None:
        started = time.time()
        self._set_working(doc, page, mode, "reading")
        image = render.render_page(self.store.pdf(doc), page, self.store.image(doc, page))
        lines = self.store.lines(doc, page)
        if lines is None:
            lines = find_lines(self.store.pdf(doc), page, image)
            self.store.save_lines(doc, page, lines)
        current = self.store.document(doc)
        engine, model = current["engine"], current.get("model") or ""
        effort = current.get("effort") or "medium"
        if lines:
            self._set_working(doc, page, mode, "explaining")
            log.info("explaining doc=%s page=%s mode=%s engine=%s model=%s effort=%s voice=%s",
                     doc, page, mode, engine, model or "(default)", effort, current.get("voice") or "heart")
            result = engines.explain(engine, image, lines, mode, model, effort)
            log.info("explained doc=%s page=%s in %.0fs (%s steps)", doc, page, time.time() - started, len(result.steps))
        else:
            result = lecture.Page(title="No text on this page", skip=True, steps=[])
        try:
            self.store.save_lecture(doc, page, mode, engine, result)
        except sqlite3.IntegrityError:
            pass  # the document was removed meanwhile

    def _speak_sources(self) -> list[tuple[str, int, int, str, list[int], str]]:
        """Where speech is wanted, in order: watched pages, then builds — each with its document's voice."""
        sources = []
        if self.focus:
            f = self.focus
            sources.append((f.doc, f.page, f.step, f.mode, self._wanted(f), self._voice_of(f.doc)))
        for doc, mode in self.store.builds():
            if any(s[0] == doc and s[3] == mode for s in sources):
                continue
            row = self.store.document(doc)
            if row:
                sources.append((doc, row["first"], 0, mode, list(range(row["first"], row["last"] + 1)), row.get("voice") or "heart"))
        return sources

    def _speak_next(self) -> bool:
        if self.voice_trouble:
            return False
        for doc, focus_page, focus_step, mode, pages, voice_id in self._speak_sources():
            for page in pages:
                found = self.store.lecture(doc, page, mode)
                if not found:
                    continue
                steps = found[0].steps
                start = min(focus_step, len(steps)) if page == focus_page else 0
                for step in [*steps[start:], *steps[:start]]:
                    out = self.store.audio(doc, voice.key(step.narration, voice_id))
                    if out.exists():
                        continue
                    try:
                        voice.speak(step.narration, out, voice=voice_id)
                    except voice.VoiceError as exc:
                        log.warning("%s", exc)
                        self.voice_trouble = str(exc)
                        return False
                    self._clean_up(doc)
                    return True
        return False
