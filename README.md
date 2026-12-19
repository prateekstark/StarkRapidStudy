# StarkRapidStudy

**Turns a PDF into a lecture.** An AI teacher explains each page aloud while the part it is talking about lights up. Keep what matters as highlights and cards, and revise them later.

![A mind map with one branch lit up, next to the spoken explanation](docs/player.png)

It also works on pages that are only pictures, such as mind maps and scans. The page above has no text in its PDF at all. Try it yourself with [docs/sample.pdf](docs/sample.pdf).

## What it does

- **Explains, not just reads.** Each page becomes a few short steps that say what a point means and why it matters for an exam.
- **Points exactly.** The lines being explained light up, and the captions follow the voice.
- **Two paces.** Quick gives the main points of a page in a minute or two. Full covers everything worth learning.
- **Separates its own knowledge from your notes.** Anything the AI adds is shown under "Not in the PDF". Figures that are not in the lines it points to are flagged.
- **Keeps what you choose.** One key highlights or clips a step. Drag over any part of the page to clip it with its picture.
- **Brings it back.** Cards return after growing gaps, and each one can show the exact spot it came from.
- **Costs nothing extra.** It uses the AI account you are already signed in to, and refuses paid API use.

## Start

You need Linux, [uv](https://docs.astral.sh/uv/), MuPDF's tools and ffmpeg:

```bash
sudo apt install mupdf-tools ffmpeg
```

You also need at least one teacher, signed in:

| Teacher | Needs | In testing |
|---|---|---|
| ChatGPT (default) | `codex` | 25 to 45 seconds a page |
| Claude | `claude` | 20 to 50 seconds a page |
| Antigravity | `agy` | Good, but 2 to 3 minutes a page |
| OpenRouter | `OPENROUTER_API_KEY` | Only models ending in `:free`, which were often busy |
| Gemini | `gemini` | Did not answer on the test computer |

Then:

```bash
git clone https://github.com/prateekstark/StarkRapidStudy.git
cd StarkRapidStudy
./run.sh
```

The first start downloads about 150 MB of Python packages, which take up 420 MB. The app then opens at http://127.0.0.1:8460. Add a PDF, choose the pages and the pace, and press **Start lecture**. The first page takes up to a minute. After that, two pages are always prepared ahead.

### Voice

Speech is made on your own computer by [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), through a separate project called StarkTTS. The app looks for it in the folder next to this one, or wherever `STARKTTS_DIR` points. StarkTTS is not published yet. Without it, lectures play as timed captions with no sound.

## Keys

| In a lecture | |
|---|---|
| `Space` | Play or pause |
| `←` `→` | Previous or next step |
| `Shift` + `←` `→` | Previous or next page |
| `R` | Repeat the step |
| `H` | Highlight the step, or take the highlight away |
| `C` | Clip the step as a card. Again to change the card |
| `Z` | Zoom in and follow the lecture |
| `M` | Mute |

Click any part of the page to jump to where it is explained.

| In revision | |
|---|---|
| `Space` | Show the answer |
| `1` to `4` | Again, Hard, Good, Easy |
| `P` | Show where the card comes from |

## Revision

![The revision screen with three cards and a highlight](docs/revision.png)

Cards follow the same timing rules as [StarkStudy](https://github.com/prateekstark/StarkStudy), a flashcard app for the phone. Forgotten cards come back in the same session.

To take cards to the phone, choose a subject under **Take cards to StarkStudy** and put the file in that project's `content/incoming/` folder. Then run `node scripts/build-pack.mjs` there. StarkStudy's repository is public, so do not push cards made from material you may not share.

## Privacy and cost

- The picture and text of a page go to the teacher you chose. Everything else stays on your computer, in `data/`: your PDFs, the voice, highlights, cards and progress.
- The app only answers your own computer, and other web sites cannot reach it.
- Text in a PDF could try to give the AI orders. The command line teachers therefore run in read-only modes, in an empty folder that holds only that page.
- Command line teachers never see API keys, so they can only use the account you are signed in to. If that account allows paid extra usage, turn it off there, because the app cannot see the setting.
- When a teacher is busy or at its limit, the lecture stops and lets you choose another. Finished pages are kept and never asked for twice.

The spoken explanations are written by an AI and can be wrong. Check anything important against the page.

## How it works

```mermaid
flowchart LR
    A[Page image] --> B[OCR and PDF text<br>give numbered lines]
    B --> C[Teacher explains<br>and cites line numbers]
    C --> D[Answer is checked]
    D --> E[Voice for each step]
    E --> F[Player lights up<br>the cited lines]
    F --> G[Highlights and cards]
```

AI models are poor at saying *where* something is on a page. So the app finds every line itself, gives each one a number, and asks the teacher to answer with numbers. The highlight is then always on real text, whichever teacher is used.

| File | Job |
|---|---|
| `app/render.py` | Draws pages and reads the text stored in the PDF |
| `app/lines.py` | Finds and numbers every line, with OCR where needed |
| `app/engines.py` | Asks a teacher. One small function for each |
| `app/lecture.py` | The shape of a lecture, and the checks on an answer |
| `app/voice.py` | Writes out figures such as `₹2,76,831 crore` and records speech |
| `app/prepare.py` | Prepares pages in the background |
| `app/clips.py`, `app/srs.py` | Cards, and when they come back |
| `app/store.py` | Everything that is saved, in SQLite |
| `app/server.py` | The web app |
| `app/prompts/` | How the teacher teaches, in plain text |
| `web/` | The screens, in plain JavaScript with nothing to build |

**To change how it teaches,** edit [app/prompts/teacher.md](app/prompts/teacher.md). It is written for the Indian civil services exam (UPSC). The change applies to pages that have not been explained yet.

**To add a teacher,** write a function in `app/engines.py` that takes a page and returns JSON, and add it to `ENGINES`.

## Tests

```bash
PYTHONPATH= uv run pytest
```

They use a pretend teacher and voice, so they need no account. `PYTHONPATH=` keeps out packages that other software, such as ROS, adds for a different Python version.
