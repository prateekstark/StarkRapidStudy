"""Phase 0: ask one engine to explain pages. Saves the lecture and the lines each step lights up."""
import json
import re
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import engines, lecture, lines, render

COLOURS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#008080", "#9a6324", "#808000", "#000075", "#f032e6", "#800000", "#469990"]
pdf, engine, out = Path(sys.argv[1]), sys.argv[2], Path("data/phase0")
model = ""
mode = "full"
for arg in sys.argv[3:]:
    if arg in engines.MODES:
        mode = arg
        continue
    if not arg.isdigit():
        model = arg
        continue
    page = int(arg)
    label = engine + ("-" + re.sub(r"\W+", "-", model) if model else "") + ("-quick" if mode == "quick" else "")
    image = render.render_page(pdf, page, out / f"p{page}.png")
    found = lines.find_lines(pdf, page, image)
    t = time.time()
    try:
        result = engines.explain(engine, image, found, mode, model)
    except (engines.EngineError, lecture.LectureError) as exc:
        print(f"{label} p{page}: {getattr(exc, 'kind', 'bad answer')} after {time.time() - t:.0f}s: {str(exc)[:500]}")
        if getattr(exc, "kind", "") in ("signed_out", "limit", "missing"):
            break
        continue
    took = time.time() - t
    words = sum(len(s.narration.split()) for s in result.steps)
    cited = {i for s in result.steps for i in s.line_ids}
    bad = {s.heading: n for s in result.steps if (n := lecture.unsupported_numbers(s, found))}
    print(f"{label} p{page}: {took:.0f}s, {len(result.steps)} steps, {words} words, {len(cited)}/{len(found)} lines, unsupported {bad}")
    (out / f"p{page}-{label}.json").write_text(json.dumps({"seconds": took, **result.model_dump()}, indent=1, ensure_ascii=False))
    im = Image.open(image).convert("RGB")
    draw = ImageDraw.Draw(im)
    by_id = {l.id: l for l in found}
    for n, step in enumerate(result.steps):
        for i in step.line_ids:
            b = by_id[i].box
            box = [b[0] * im.width - 2, b[1] * im.height - 1, b[2] * im.width + 2, b[3] * im.height + 1]
            draw.rectangle(box, outline=COLOURS[n % 12], width=3)
            draw.text((box[0] - 16, box[1]), str(n + 1), fill=COLOURS[n % 12], font_size=18)
    im.save(out / f"p{page}-{label}.png")
