"""Phase 0: how well do we find the lines on a page? Writes boxes drawn over the page."""
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import lines, render

pdf, out = Path(sys.argv[1]), Path("data/phase0")
for page in map(int, sys.argv[2:]):
    image = render.render_page(pdf, page, out / f"p{page}.png")
    t = time.time()
    found = lines.find_lines(pdf, page, image)
    print(f"\n=== page {page}: {len(found)} lines, {time.time() - t:.1f}s, image {Image.open(image).size}")
    print(lines.as_prompt(found))
    im = Image.open(image).convert("RGB")
    draw = ImageDraw.Draw(im)
    for l in found:
        box = [l.box[0] * im.width, l.box[1] * im.height, l.box[2] * im.width, l.box[3] * im.height]
        draw.rectangle(box, outline="red" if l.source == "ocr" else "blue", width=2)
        draw.text((box[0] - 22, box[1]), str(l.id), fill="magenta")
    im.save(out / f"p{page}-lines.png")
