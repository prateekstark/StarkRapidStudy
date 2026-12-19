"""Find every line of text on a page and where it is.

The AI is given these lines by number and answers with numbers, so highlights
never depend on coordinates guessed by a model.
"""
from __future__ import annotations

import threading
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel

from . import render

Box = tuple[float, float, float, float]  # left, top, right, bottom, as fractions of the page
MIN_SCORE = 0.6

_ocr_lock = threading.Lock()


class Line(BaseModel):
    id: int
    text: str
    box: Box
    source: str  # "ocr" or "pdf"


@lru_cache(maxsize=1)
def _reader():
    from rapidocr import RapidOCR

    return RapidOCR(params={"Global.log_level": "error", "Global.max_side_len": 4000, "Global.use_cls": False})


def ocr_lines(image: Path) -> list[tuple[str, Box]]:
    from PIL import Image

    with Image.open(image) as im:
        width, height = im.size
    with _ocr_lock:  # one page at a time keeps memory use low
        found = _reader()(str(image))
    if found.boxes is None:
        return []
    out = []
    for quad, text, score in zip(found.boxes, found.txts, found.scores):
        text = " ".join(text.split())
        if not text or score < MIN_SCORE:
            continue
        xs, ys = [float(p[0]) for p in quad], [float(p[1]) for p in quad]
        out.append((text, (min(xs) / width, min(ys) / height, max(xs) / width, max(ys) / height)))
    return out


def _overlap(a: Box, b: Box) -> float:
    """Share of the smaller box that the other one covers."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / area if area > 0 else 0.0


def merge(stored: list[tuple[str, Box]], seen: list[tuple[str, Box]]) -> list[Line]:
    """Text stored in the PDF wins, because it has no reading mistakes. OCR fills in the rest."""
    kept = [(text, box, "pdf") for text, box in stored if any(c.isalnum() for c in text)]
    kept += [
        (text, box, "ocr")
        for text, box in seen
        if any(c.isalnum() for c in text) and not any(_overlap(box, b) > 0.5 for _, b in stored)
    ]
    return [Line(id=i, text=t, box=b, source=s) for i, (t, b, s) in enumerate(_reading_order(kept), start=1)]


def _reading_order(items: list[tuple[str, Box, str]]) -> list[tuple[str, Box, str]]:
    """Group lines that sit under each other, so a mind map branch reads as one run."""
    groups: list[list[tuple[str, Box, str]]] = []
    for item in sorted(items, key=lambda i: (i[1][1], i[1][0])):
        box = item[1]
        height = box[3] - box[1]
        best = None
        for group in groups:
            last = group[-1][1]
            gap = box[1] - last[3]
            shared = min(box[2], last[2]) - max(box[0], last[0])
            if -0.5 * height <= gap <= 1.3 * height and shared > 0.3 * min(box[2] - box[0], last[2] - last[0]):
                if best is None or last[3] > best[-1][1][3]:
                    best = group
        if best is None:
            groups.append([item])
        else:
            best.append(item)
    groups.sort(key=lambda g: (round(min(i[1][0] for i in g) * 4), g[0][1][1]))
    return [item for group in groups for item in group]


def find_lines(pdf: Path, page: int, image: Path) -> list[Line]:
    return merge(render.text_layer(pdf, page), ocr_lines(image))


def as_prompt(lines: list[Line]) -> str:
    """The lines as the AI sees them, with rough positions to tell columns apart."""
    return "\n".join(
        f"L{l.id} [x{round(l.box[0] * 100)} y{round(l.box[1] * 100)}] {l.text}" for l in lines
    )
