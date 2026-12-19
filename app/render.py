"""Page images and PDF facts, through MuPDF's command line tool."""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

# 1 PDF point is 1/72 inch. 160 dpi makes an A4 page about 1870 px on its long
# side: enough for small mind map text, and inside every engine's image limits.
PAGE_DPI = 160


class PDFError(Exception):
    """A problem we can explain to the user."""


def _run(cmd: list[str], timeout: int = 120) -> bytes:
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise PDFError(f"{Path(cmd[0]).name} is not installed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise PDFError("This page took too long to process.") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        raise PDFError(detail[-1] if detail else "The PDF could not be read.")
    return proc.stdout


def page_count(pdf: Path) -> int:
    match = re.search(rb"^Pages:\s*(\d+)", _run(["mutool", "info", str(pdf), "1"]), re.M)
    if not match:
        raise PDFError("This file could not be read as a PDF.")
    return int(match.group(1))


def render_page(pdf: Path, page: int, out: Path, dpi: int = PAGE_DPI) -> Path:
    """Draw a page (counted from 1) as a PNG. Keeps an image that already exists."""
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f"{out.stem}.{uuid4().hex}.tmp.png")  # the viewer and the worker may both draw it
    _run(["mutool", "draw", "-q", "-r", str(dpi), "-o", str(tmp), str(pdf), str(page)])
    if not tmp.exists() or tmp.stat().st_size == 0:
        raise PDFError(f"Page {page} could not be drawn.")
    os.replace(tmp, out)
    return out


def text_layer(pdf: Path, page: int) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Text lines stored in the PDF, with boxes as fractions of the page."""
    with tempfile.TemporaryDirectory(prefix="rapidstudy-") as tmp:
        xml = Path(tmp) / "page.xml"
        _run(["mutool", "draw", "-q", "-F", "stext", "-o", str(xml), str(pdf), str(page)])
        try:
            root = ET.parse(xml).getroot()
        except ET.ParseError:
            return []  # the page is still readable through OCR
    el = root.find("page")
    if el is None:
        return []
    width, height = float(el.get("width", 0)), float(el.get("height", 0))
    if not width or not height:
        return []
    out = []
    for line in el.iter("line"):
        text = " ".join("".join(c.get("c", "") for c in line.iter("char")).split())
        box = [float(v) for v in line.get("bbox", "").split()]
        if text and len(box) == 4:
            out.append((text, (box[0] / width, box[1] / height, box[2] / width, box[3] / height)))
    return out
