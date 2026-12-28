"""Quick ways through a PDF, made from lectures that are already stored. Nothing here asks an AI."""
from __future__ import annotations

import re

from .lecture import Page
from .store import Store

OTHER = {"quick": "full", "full": "quick"}


def lectures(store: Store, doc: dict) -> dict[int, tuple[str, Page]]:
    """Every explained page of the chosen range: in the document's pace, or in the other one where that is missing."""
    found = {}
    for mode in (OTHER[doc["mode"]], doc["mode"]):  # the document's own pace comes last and wins
        found |= {n: (mode, page) for n, page in store.lectures(doc["id"], mode) if not page.skip}
    return dict(sorted(found.items()))


def _worth_listing(fact: str, title: str) -> bool:
    """Leaves out bare labels: a fact has a figure in it or says something in a few words."""
    if fact.strip().lower() == title.strip().lower():
        return False
    return bool(re.search(r"\d", fact)) or len(fact.split()) >= 4


def sheet(store: Store, doc: dict) -> list[dict]:
    """The facts of every page, once each, with the step they belong to."""
    marked: dict[int, list[str]] = {}
    for item in store.highlights(doc["id"]):
        if item["text"]:
            marked.setdefault(item["page"], []).append(item["text"])
    out = []
    for number, (mode, page) in lectures(store, doc).items():
        facts, seen = [], set()
        for n, step in enumerate(page.steps):
            for fact in step.key_facts:
                same = re.sub(r"\W+", "", fact).lower()
                if same and same not in seen and _worth_listing(fact, page.title):
                    seen.add(same)
                    facts.append({"text": fact, "tag": step.exam_tag, "step": n})
        if facts or number in marked:
            out.append({"page": number, "mode": mode, "title": page.title, "facts": facts, "highlights": marked.get(number, [])})
    return out


def recall(store: Store, doc: dict, first: int, last: int) -> list[dict]:
    """The question that comes with every step, in page order."""
    kept = {(c["page"], c["q"].strip().lower()) for c in store.cards(doc["id"])}
    out = []
    for number, (mode, page) in lectures(store, doc).items():
        if not first <= number <= last:
            continue
        boxes = {l.id: l.box for l in store.lines(doc["id"], number) or []}
        for n, step in enumerate(page.steps):
            q, a = step.card.q.strip(), step.card.a.strip()
            if q and a:
                out.append({"doc": doc["id"], "page": number, "mode": mode, "step": n, "heading": step.heading, "q": q, "a": a,
                            "tag": step.exam_tag, "boxes": [boxes[i] for i in step.line_ids if i in boxes],
                            "kept": (number, q.lower()) in kept})
    return out


def _snippet(text: str, words: list[str], length: int = 150) -> str:
    low = text.lower()
    at = min((i for i in (low.find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - 50)
    if start:
        start = text.find(" ", start) + 1 or start
    cut = text[start : start + length].strip()
    return f"{'…' if start else ''}{cut}{'…' if start + length < len(text) else ''}"


def search(store: Store, query: str, limit: int = 40) -> list[dict]:
    """Places where every word appears together: a step of a lecture, a card, or else the page itself."""
    words = [w for w in re.split(r"\s+", query.lower().strip()) if w]
    if not words:
        return []
    hits: list[tuple[int, dict]] = []

    def has(text: str) -> bool:
        low = text.lower()
        return all(w in low for w in words)

    for doc in store.documents():
        found: set[int] = set()
        base = {"doc": doc["id"], "name": doc["name"]}
        for number, (_, page) in lectures(store, doc).items():
            for n, step in enumerate(page.steps):
                body = " ".join([step.narration, *step.key_facts, step.background])
                if has(f"{page.title} {step.heading}"):
                    rank = 0
                elif has(f"{step.heading} {body}"):
                    rank = 1
                else:
                    continue
                if rank == 0 and not has(step.heading) and n:
                    continue  # the page title matched: its first step stands for the page
                found.add(number)
                hits.append((rank, {**base, "kind": "lecture", "page": number, "step": n, "title": step.heading,
                                    "text": _snippet(body, words)}))
        for card in store.cards(doc["id"]):
            if has(f"{card['q']} {card['a']}"):
                hits.append((1, {**base, "kind": "card", "page": card["page"], "title": card["q"], "text": _snippet(card["a"], words)}))
        for number, text in store.page_texts(doc["id"]):
            if number not in found and doc["first"] <= number <= doc["last"] and has(text):
                hits.append((2, {**base, "kind": "page", "page": number, "title": f"Page {number}", "text": _snippet(text, words)}))
    hits.sort(key=lambda h: h[0])
    return [hit for _, hit in hits[:limit]]
