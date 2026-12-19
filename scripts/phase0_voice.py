"""Phase 0: how fast is speech on this computer, compared with playing it?"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import voice

steps = json.loads(Path(sys.argv[1]).read_text())["steps"]
t = time.time()
voice._engine()
print(f"load {time.time() - t:.1f}s")
made = spoken = words = 0.0
for n, step in enumerate(steps, start=1):
    t = time.time()
    length = voice.speak(step["narration"], Path(f"data/phase0/audio/{n:02}.mp3"))
    made, spoken, words = made + time.time() - t, spoken + length, words + len(step["narration"].split())
    print(f"{n:2} {step['heading'][:34]:34} made in {time.time() - t:5.1f}s, plays {length:5.1f}s", flush=True)
print(f"total: made in {made:.0f}s, plays {spoken:.0f}s, {made / spoken:.2f}x real time, {words / spoken * 60:.0f} words per minute")
