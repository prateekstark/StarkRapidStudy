"""What the app remembers: documents, finished lectures and where you stopped."""
from __future__ import annotations

import json
import secrets
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from pydantic import TypeAdapter

from .lecture import Page
from .lines import Box, Line
from .srs import Srs

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, pages INTEGER NOT NULL,
    first INTEGER NOT NULL, last INTEGER NOT NULL, engine TEXT NOT NULL, model TEXT NOT NULL DEFAULT '',
    voice TEXT NOT NULL DEFAULT 'heart',
    effort TEXT NOT NULL DEFAULT 'medium',
    mode TEXT NOT NULL,
    page INTEGER NOT NULL, step INTEGER NOT NULL DEFAULT 0, started INTEGER NOT NULL DEFAULT 0,
    created REAL NOT NULL, opened REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS lines (
    doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL, json TEXT NOT NULL,
    PRIMARY KEY (doc, page)
);
CREATE TABLE IF NOT EXISTS lectures (
    doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL, mode TEXT NOT NULL,
    engine TEXT NOT NULL, json TEXT NOT NULL, created REAL NOT NULL,
    PRIMARY KEY (doc, page, mode)
);
CREATE TABLE IF NOT EXISTS highlights (
    id TEXT PRIMARY KEY, doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL,
    boxes TEXT NOT NULL, text TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY, doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL,
    boxes TEXT NOT NULL, q TEXT NOT NULL, a TEXT NOT NULL, tag TEXT NOT NULL, picture INTEGER NOT NULL,
    srs TEXT, due INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS builds (
    doc TEXT PRIMARY KEY REFERENCES documents ON DELETE CASCADE, mode TEXT NOT NULL, started REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS highlights_by_page ON highlights (doc, page);
CREATE INDEX IF NOT EXISTS cards_by_page ON cards (doc, page);
"""
_LINES = TypeAdapter(list[Line])
EDITABLE = {"name", "first", "last", "engine", "model", "voice", "effort", "mode", "page", "step", "started", "opened"}


class Store:
    def __init__(self, root: Path):
        self.root = root
        (root / "docs").mkdir(parents=True, exist_ok=True)
        with closing(self._open()) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(_SCHEMA)
            columns = {r[1] for r in db.execute("PRAGMA table_info(documents)")}
            if "model" not in columns:  # a database from before per-document models
                db.execute("ALTER TABLE documents ADD COLUMN model TEXT NOT NULL DEFAULT ''")
            if "voice" not in columns:  # a database from before per-document voices
                db.execute("ALTER TABLE documents ADD COLUMN voice TEXT NOT NULL DEFAULT 'heart'")
            if "effort" not in columns:  # a database from before per-document effort
                db.execute("ALTER TABLE documents ADD COLUMN effort TEXT NOT NULL DEFAULT 'medium'")

    def _open(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.root / "study.db", timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def _read(self, sql: str, *args) -> list[sqlite3.Row]:
        with closing(self._open()) as db:
            return db.execute(sql, args).fetchall()

    def _write(self, sql: str, *args) -> None:
        with closing(self._open()) as db, db:
            db.execute(sql, args)

    # ------------------------------------------------------------- documents
    def folder(self, doc: str) -> Path:
        return self.root / "docs" / doc

    def pdf(self, doc: str) -> Path:
        return self.folder(doc) / "document.pdf"

    def image(self, doc: str, page: int) -> Path:
        return self.folder(doc) / "pages" / f"{page}.png"

    def audio(self, doc: str, key: str) -> Path:
        return self.folder(doc) / "audio" / f"{key}.mp3"

    def add(self, pdf: Path, name: str, pages: int, engine: str) -> dict:
        doc, now = secrets.token_hex(8), time.time()
        self.folder(doc).mkdir(parents=True)
        try:
            shutil.move(pdf, self.pdf(doc))
            self._write(
                "INSERT INTO documents (id, name, pages, first, last, engine, model, voice, effort, mode, page, created, opened)"
                " VALUES (?, ?, ?, 1, ?, ?, '', 'heart', 'medium', 'quick', 1, ?, ?)",
                doc, name, pages, pages, engine, now, now,
            )
        except Exception:
            shutil.rmtree(self.folder(doc), ignore_errors=True)
            raise
        return self.document(doc)

    def document(self, doc: str) -> dict | None:
        rows = self._read("SELECT * FROM documents WHERE id = ?", doc)
        return dict(rows[0]) if rows else None

    def documents(self) -> list[dict]:
        return [dict(r) for r in self._read("SELECT * FROM documents ORDER BY opened DESC")]

    def update(self, doc: str, **changes) -> None:
        assert changes.keys() <= EDITABLE, changes
        names = ", ".join(f"{name} = ?" for name in changes)
        self._write(f"UPDATE documents SET {names} WHERE id = ?", *changes.values(), doc)

    def remove(self, doc: str) -> None:
        self._write("DELETE FROM documents WHERE id = ?", doc)
        shutil.rmtree(self.folder(doc), ignore_errors=True)

    # ----------------------------------------------------------------- pages
    def lines(self, doc: str, page: int) -> list[Line] | None:
        rows = self._read("SELECT json FROM lines WHERE doc = ? AND page = ?", doc, page)
        return _LINES.validate_json(rows[0]["json"]) if rows else None

    def save_lines(self, doc: str, page: int, lines: list[Line]) -> None:
        self._write("INSERT OR REPLACE INTO lines VALUES (?, ?, ?)", doc, page, _LINES.dump_json(lines).decode())

    def lecture(self, doc: str, page: int, mode: str) -> tuple[Page, str] | None:
        """The lecture and the engine that wrote it."""
        rows = self._read(
            "SELECT json, engine FROM lectures WHERE doc = ? AND page = ? AND mode = ?", doc, page, mode
        )
        return (Page.model_validate_json(rows[0]["json"]), rows[0]["engine"]) if rows else None

    def save_lecture(self, doc: str, page: int, mode: str, engine: str, lecture: Page) -> None:
        self._write(
            "INSERT OR REPLACE INTO lectures VALUES (?, ?, ?, ?, ?, ?)",
            doc, page, mode, engine, json.dumps(lecture.model_dump(), ensure_ascii=False), time.time(),
        )

    # ------------------------------------------------- highlights and cards
    def picture(self, doc: str, card: str) -> Path:
        return self.folder(doc) / "clips" / f"{card}.png"

    def highlights(self, doc: str | None = None, page: int | None = None) -> list[dict]:
        rows = self._read(
            "SELECT * FROM highlights WHERE (?1 IS NULL OR doc = ?1) AND (?2 IS NULL OR page = ?2) ORDER BY created",
            doc, page,
        )
        return [{**dict(r), "boxes": json.loads(r["boxes"])} for r in rows]

    def add_highlight(self, doc: str, page: int, boxes: list[Box], text: str) -> dict:
        new = secrets.token_hex(8)
        self._write("INSERT INTO highlights VALUES (?, ?, ?, ?, ?, ?)", new, doc, page, json.dumps(boxes), text, time.time())
        return next(h for h in self.highlights(doc, page) if h["id"] == new)

    def remove_highlight(self, highlight: str) -> None:
        self._write("DELETE FROM highlights WHERE id = ?", highlight)

    def cards(self, doc: str | None = None, page: int | None = None, due: int | None = None) -> list[dict]:
        """Cards, newest last. With `due`, only those to be revised by then, the longest waiting first."""
        rows = self._read(
            "SELECT * FROM cards WHERE (?1 IS NULL OR doc = ?1) AND (?2 IS NULL OR page = ?2) AND (?3 IS NULL OR due <= ?3)"
            f" ORDER BY {'due, created' if due is not None else 'created'}",
            doc, page, due,
        )
        return [self._card(r) for r in rows]

    @staticmethod
    def _card(row: sqlite3.Row) -> dict:
        return {**dict(row), "boxes": json.loads(row["boxes"]), "picture": bool(row["picture"]),
                "srs": json.loads(row["srs"]) if row["srs"] else None}

    def card(self, card: str) -> dict | None:
        rows = self._read("SELECT * FROM cards WHERE id = ?", card)
        return self._card(rows[0]) if rows else None

    def add_card(self, card: str, doc: str, page: int, boxes: list[Box], q: str, a: str, tag: str, picture: bool) -> dict:
        self._write(
            "INSERT INTO cards (id, doc, page, boxes, q, a, tag, picture, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            card, doc, page, json.dumps(boxes), q, a, tag, int(picture), time.time(),
        )
        return self.card(card)

    def edit_card(self, card: str, q: str, a: str) -> None:
        self._write("UPDATE cards SET q = ?, a = ? WHERE id = ?", q, a, card)

    def schedule(self, card: str, srs: Srs) -> None:
        self._write("UPDATE cards SET srs = ?, due = ? WHERE id = ?", json.dumps(srs), srs["due"], card)

    def remove_card(self, card: dict) -> None:
        self._write("DELETE FROM cards WHERE id = ?", card["id"])
        self.picture(card["doc"], card["id"]).unlink(missing_ok=True)

    def due(self, now: int) -> dict[str, int]:
        """How many cards are waiting in each document."""
        return {r["doc"]: r["n"] for r in self._read("SELECT doc, COUNT(*) AS n FROM cards WHERE due <= ? GROUP BY doc", now)}

    def finished(self, doc: str) -> int:
        """How many pages have a lecture, in either mode."""
        return self._read("SELECT COUNT(DISTINCT page) AS n FROM lectures WHERE doc = ?", doc)[0]["n"]

    def prepared_counts(self, doc: str) -> dict[str, int]:
        """Pages with a lecture inside the chosen range, counted per pace."""
        rows = self._read(
            "SELECT l.mode, COUNT(*) AS n FROM lectures l JOIN documents d ON d.id = l.doc"
            " WHERE l.doc = ? AND l.page BETWEEN d.first AND d.last GROUP BY l.mode", doc,
        )
        return {"quick": 0, "full": 0, **{r["mode"]: r["n"] for r in rows}}

    # ------------------------------------------------------- whole-lecture builds
    # A build is only the request; what is done is whatever lectures and audio
    # are already stored. Closing the app mid-build therefore loses nothing:
    # on the next start the missing pages are simply picked up again.
    def start_build(self, doc: str, mode: str) -> None:
        self._write("INSERT OR REPLACE INTO builds VALUES (?, ?, ?)", doc, mode, time.time())

    def stop_build(self, doc: str) -> None:
        self._write("DELETE FROM builds WHERE doc = ?", doc)

    def build(self, doc: str) -> dict | None:
        rows = self._read("SELECT * FROM builds WHERE doc = ?", doc)
        return dict(rows[0]) if rows else None

    def builds(self) -> list[tuple[str, str]]:
        """Documents being built whole, oldest first: (doc, mode)."""
        return [(r["doc"], r["mode"]) for r in self._read("SELECT * FROM builds ORDER BY started")]

    def lectures(self, doc: str, mode: str) -> list[tuple[int, Page]]:
        """Every finished page of one pace inside the chosen range, for the transcript."""
        rows = self._read(
            "SELECT l.page, l.json FROM lectures l JOIN documents d ON d.id = l.doc"
            " WHERE l.doc = ? AND l.mode = ? AND l.page BETWEEN d.first AND d.last ORDER BY l.page",
            doc, mode,
        )
        return [(r["page"], Page.model_validate_json(r["json"])) for r in rows]
