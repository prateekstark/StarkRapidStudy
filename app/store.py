"""What the app remembers: documents, finished lectures and where you stopped."""
from __future__ import annotations

import datetime
import json
import secrets
import shutil
import sqlite3
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from pydantic import TypeAdapter

from .lecture import Page
from .lines import Box, Line
from .srs import Srs
from .tutor import Quiz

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
CREATE TABLE IF NOT EXISTS tutor_messages (
    id TEXT PRIMARY KEY, doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL,
    role TEXT NOT NULL, content TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS quizzes (
    doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL, mode TEXT NOT NULL,
    engine TEXT NOT NULL, json TEXT NOT NULL, created REAL NOT NULL,
    PRIMARY KEY (doc, page, mode)
);
CREATE TABLE IF NOT EXISTS quiz_attempts (
    id TEXT PRIMARY KEY, doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL,
    score INTEGER NOT NULL, total INTEGER NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS study_log (
    day TEXT PRIMARY KEY, pages INTEGER NOT NULL DEFAULT 0, cards INTEGER NOT NULL DEFAULT 0,
    quizzes INTEGER NOT NULL DEFAULT 0, questions INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS studied (
    doc TEXT NOT NULL REFERENCES documents ON DELETE CASCADE, page INTEGER NOT NULL, day TEXT NOT NULL,
    PRIMARY KEY (doc, page)
);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS highlights_by_page ON highlights (doc, page);
CREATE INDEX IF NOT EXISTS cards_by_page ON cards (doc, page);
CREATE INDEX IF NOT EXISTS tutor_by_page ON tutor_messages (doc, page, created);
"""
_LINES = TypeAdapter(list[Line])
NEW_PER_DAY = 20


@lru_cache(maxsize=2048)
def _read_page(text: str) -> Page:
    """Checking a stored lecture takes a while and whole documents are read often. Treat the result as read-only."""
    return Page.model_validate_json(text)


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
        return (_read_page(rows[0]["json"]), rows[0]["engine"]) if rows else None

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

    def queue(self, doc: str | None, now: int) -> list[dict]:
        """Cards to revise now: every card that came back, then new ones up to the daily number.

        Without that number, keeping a whole PDF's cards at once would bury the student.
        """
        waiting = self.cards(doc, due=now)
        new = [c for c in waiting if not c["srs"]]
        return [c for c in waiting if c["srs"]] + new[: self._new_left()]

    def _new_left(self) -> int:
        midnight = datetime.datetime.combine(datetime.date.today(), datetime.time()).timestamp() * 1000
        begun = sum(json.loads(r["srs"])["first"] >= midnight for r in self._read("SELECT srs FROM cards WHERE srs IS NOT NULL"))
        return max(0, self.new_per_day() - begun)

    def new_per_day(self) -> int:
        rows = self._read("SELECT value FROM settings WHERE name = 'new_per_day'")
        return int(rows[0]["value"]) if rows else NEW_PER_DAY

    def set_new_per_day(self, number: int) -> None:
        self._write("INSERT OR REPLACE INTO settings VALUES ('new_per_day', ?)", str(number))

    # ------------------------------------------------------- pages studied
    def mark_studied(self, doc: str, page: int) -> None:
        """Remember that a page was gone through. Counts once a day in the study log."""
        rows = self._read("SELECT day FROM studied WHERE doc = ? AND page = ?", doc, page)
        if rows and rows[0]["day"] == self._today():
            return
        self._write("INSERT OR REPLACE INTO studied VALUES (?, ?, ?)", doc, page, self._today())
        self.log_activity(pages=1)

    def studied(self, doc: str) -> set[int]:
        return {r["page"] for r in self._read(
            "SELECT s.page FROM studied s JOIN documents d ON d.id = s.doc WHERE s.doc = ? AND s.page BETWEEN d.first AND d.last", doc)}

    def page_texts(self, doc: str) -> list[tuple[int, str]]:
        """The words found on each page, for searching."""
        return [(r["page"], " ".join(line["text"] for line in json.loads(r["json"])))
                for r in self._read("SELECT page, json FROM lines WHERE doc = ? ORDER BY page", doc)]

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
        return [(r["page"], _read_page(r["json"])) for r in rows]

    # ------------------------------------------------------- tutor Q&A
    def tutor_messages(self, doc: str, page: int | None = None) -> list[dict]:
        rows = self._read(
            "SELECT * FROM tutor_messages WHERE doc = ? AND (? IS NULL OR page = ?) ORDER BY created, rowid",
            doc, page, page,
        )
        return [dict(r) for r in rows]

    def add_tutor_message(self, doc: str, page: int, role: str, content: str) -> dict:
        mid = secrets.token_hex(8)
        now = time.time()
        self._write(
            "INSERT INTO tutor_messages VALUES (?, ?, ?, ?, ?, ?)",
            mid, doc, page, role, content, now,
        )
        return {"id": mid, "doc": doc, "page": page, "role": role, "content": content, "created": now}

    def clear_tutor_messages(self, doc: str, page: int) -> None:
        self._write("DELETE FROM tutor_messages WHERE doc = ? AND page = ?", doc, page)

    # ------------------------------------------------------- quizzes
    def quiz(self, doc: str, page: int, mode: str) -> tuple[Quiz, str] | None:
        rows = self._read(
            "SELECT json, engine FROM quizzes WHERE doc = ? AND page = ? AND mode = ?", doc, page, mode
        )
        return (Quiz.model_validate_json(rows[0]["json"]), rows[0]["engine"]) if rows else None

    def save_quiz(self, doc: str, page: int, mode: str, engine: str, quiz: Quiz) -> None:
        self._write(
            "INSERT OR REPLACE INTO quizzes VALUES (?, ?, ?, ?, ?, ?)",
            doc, page, mode, engine, json.dumps(quiz.model_dump(), ensure_ascii=False), time.time(),
        )

    def save_quiz_attempt(self, doc: str, page: int, score: int, total: int) -> dict:
        aid = secrets.token_hex(8)
        now = time.time()
        self._write("INSERT INTO quiz_attempts VALUES (?, ?, ?, ?, ?, ?)", aid, doc, page, score, total, now)
        return {"id": aid, "doc": doc, "page": page, "score": score, "total": total, "created": now}

    # ------------------------------------------------------- study log & stats
    @staticmethod
    def _today() -> str:
        return datetime.date.today().isoformat()

    def log_activity(self, *, pages: int = 0, cards: int = 0, quizzes: int = 0, questions: int = 0) -> None:
        day = self._today()
        with closing(self._open()) as db, db:
            db.execute(
                "INSERT INTO study_log (day, pages, cards, quizzes, questions) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(day) DO UPDATE SET"
                " pages = pages + excluded.pages,"
                " cards = cards + excluded.cards,"
                " quizzes = quizzes + excluded.quizzes,"
                " questions = questions + excluded.questions",
                (day, pages, cards, quizzes, questions),
            )

    def stats(self, now_ms: int) -> dict:
        today_date = datetime.date.today()
        today_key = today_date.isoformat()
        rows = {r["day"]: dict(r) for r in self._read("SELECT * FROM study_log ORDER BY day DESC LIMIT 60")}
        today = rows.get(today_key, {"day": today_key, "pages": 0, "cards": 0, "quizzes": 0, "questions": 0})

        streak = 0
        cursor = today_date
        # Allow today to be empty yet still keep yesterday's streak alive.
        if cursor.isoformat() not in rows or not any(
            today[k] for k in ("pages", "cards", "quizzes", "questions")
        ):
            cursor -= datetime.timedelta(days=1)
        while cursor.isoformat() in rows:
            entry = rows[cursor.isoformat()]
            if not any(entry[k] for k in ("pages", "cards", "quizzes", "questions")):
                break
            streak += 1
            cursor -= datetime.timedelta(days=1)

        week = []
        for offset in range(6, -1, -1):
            d = (today_date - datetime.timedelta(days=offset)).isoformat()
            entry = rows.get(d, {"pages": 0, "cards": 0, "quizzes": 0, "questions": 0})
            total = entry["pages"] + entry["cards"] + entry["quizzes"] + entry["questions"]
            week.append({"day": d, "total": total, **{k: entry[k] for k in ("pages", "cards", "quizzes", "questions")}})

        due_n = len(self.queue(None, now_ms))
        with closing(self._open()) as db:
            docs_n = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            cards_n = db.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            highlights_n = db.execute("SELECT COUNT(*) FROM highlights").fetchone()[0]
            pages_prepared = db.execute("SELECT COUNT(DISTINCT doc || ':' || page) FROM lectures").fetchone()[0]
            questions_asked = db.execute("SELECT COUNT(*) FROM tutor_messages WHERE role = 'user'").fetchone()[0]
            q_row = db.execute("SELECT COUNT(*), COALESCE(SUM(score), 0), COALESCE(SUM(total), 0) FROM quiz_attempts").fetchone()
            quizzes_taken, q_score, q_total = q_row[0], q_row[1], q_row[2]
            mastered_n = 0
            for (raw_srs,) in db.execute("SELECT srs FROM cards WHERE srs IS NOT NULL"):
                try:
                    if json.loads(raw_srs).get("ivl", 0) >= 14:
                        mastered_n += 1
                except ValueError:
                    pass

        return {
            "streak": streak,
            "today": {k: today[k] for k in ("pages", "cards", "quizzes", "questions")},
            "week": week,
            "totals": {
                "docs": docs_n,
                "cards": cards_n,
                "due": due_n,
                "mastered": mastered_n,
                "highlights": highlights_n,
                "pages_prepared": pages_prepared,
                "quizzes_taken": quizzes_taken,
                "avg_quiz_pct": round(100 * q_score / q_total) if q_total else None,
                "questions_asked": questions_asked,
            },
        }
