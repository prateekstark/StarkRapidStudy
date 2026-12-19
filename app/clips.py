"""Parts of a page that are kept for revision, and how they leave for StarkStudy."""
from __future__ import annotations

from pathlib import Path

from .lines import Box, Line

TAGS = {"prelims": "Prelims", "mains": "Mains", "both": "Prelims and Mains"}


def select(lines: list[Line], area: Box) -> tuple[list[Box], str]:
    """The lines whose middle is in the area. Without any, the area itself, such as a photo."""
    left, top, right, bottom = area
    inside = [l for l in lines
              if top <= (l.box[1] + l.box[3]) / 2 <= bottom and min(right, l.box[2]) - max(left, l.box[0]) > 0.4 * (l.box[2] - l.box[0])]
    return [_on_page(l.box) for l in inside] or [area], " ".join(l.text for l in inside)


def _on_page(box: Box) -> Box:
    return tuple(min(1.0, max(0.0, v)) for v in box)


def crop(page: Path, area: Box, out: Path) -> None:
    from PIL import Image

    out.parent.mkdir(exist_ok=True)
    with Image.open(page) as im:
        w, h = im.size
        left, top = int(area[0] * w), int(area[1] * h)
        right, bottom = max(left + 1, round(area[2] * w)), max(top + 1, round(area[3] * h))
        im.crop((left, top, right, bottom)).save(out)


def starkstudy(cards: list[dict], names: dict[str, str], subject: str) -> dict:
    """One folder for each PDF. Cards whose answer is only a picture stay here: StarkStudy shows text."""
    kept = [c for c in cards if c["a"]]
    return {
        "folders": [{"id": f"rs-{doc}", "name": names[doc], "parentId": None, "subject": subject}
                    for doc in dict.fromkeys(c["doc"] for c in kept)],
        "cards": [{"id": f"rs-{c['id']}", "folderId": f"rs-{c['doc']}", "q": c["q"], "a": c["a"],
                   "note": f"{names[c['doc']]}, page {c['page']}", **({"tag": TAGS[c["tag"]]} if c["tag"] in TAGS else {})}
                  for c in kept],
    }
