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

    def status(self, doc: str, page: int, mode: str) -> dict:
        """What is happening with a page that has no lecture yet."""
        with self.change:
            if self.working and self.working[:3] == (doc, page, mode):
                return {"status": "working", "stage": self.working[3], "seconds": round(time.time() - self.working[4])}
            if doc in self.trouble:
                return {"status": "trouble", **self.trouble[doc]}
            return {"status": "waiting"}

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

    def _explain_next(self) -> bool:
        focus = self.focus
        if not focus or focus.doc in self.trouble:
            return False
        page = next((p for p in self._wanted(focus) if not self.store.lecture(focus.doc, p, focus.mode)), None)
        if page is None:
            return False
        try:
            self._explain(focus.doc, page, focus.mode)
        except Exception as exc:
            if not self.store.document(focus.doc):
                return True  # the document was removed meanwhile
            known = isinstance(exc, (engines.EngineError, lecture.LectureError, render.PDFError))
            if not known:
                log.exception("Page %s could not be explained", page)
            with self.change:
                self.trouble[focus.doc] = {
                    "kind": getattr(exc, "kind", "failed"), "page": page,
                    "engine": (self.store.document(focus.doc) or {}).get("engine", ""),
                    "message": str(exc) if known else "Something went wrong in the app. The terminal shows the details.",
                }
        finally:
            self._set_working()
            self._clean_up(focus.doc)
        with self.change:
            self.change.notify_all()
        return True

    def _explain(self, doc: str, page: int, mode: str) -> None:
        self._set_working(doc, page, mode, "reading")
        image = render.render_page(self.store.pdf(doc), page, self.store.image(doc, page))
        lines = self.store.lines(doc, page)
        if lines is None:
            lines = find_lines(self.store.pdf(doc), page, image)
            self.store.save_lines(doc, page, lines)
        engine = self.store.document(doc)["engine"]
        if lines:
            self._set_working(doc, page, mode, "explaining")
            result = engines.explain(engine, image, lines, mode)
        else:
            result = lecture.Page(title="No text on this page", skip=True, steps=[])
        try:
            self.store.save_lecture(doc, page, mode, engine, result)
        except sqlite3.IntegrityError:
            pass  # the document was removed meanwhile

    def _speak_next(self) -> bool:
        focus = self.focus
        if not focus or self.voice_trouble:
            return False
        for page in self._wanted(focus):
            found = self.store.lecture(focus.doc, page, focus.mode)
            if not found:
                continue
            steps = found[0].steps
            start = min(focus.step, len(steps)) if page == focus.page else 0
            for step in [*steps[start:], *steps[:start]]:
                out = self.store.audio(focus.doc, voice.key(step.narration))
                if out.exists():
                    continue
                try:
                    voice.speak(step.narration, out)
                except voice.VoiceError as exc:
                    log.warning("%s", exc)
                    self.voice_trouble = str(exc)
                    return False
                self._clean_up(focus.doc)
                return True
        return False
