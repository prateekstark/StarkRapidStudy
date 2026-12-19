# StarkRapidStudy

Turns a PDF into a lecture. A teacher explains each page by voice while the part being explained lights up, also on pages that are only pictures, such as mind maps and scans.

## Start

```bash
./run.sh
```

Opens http://127.0.0.1:8460. Add a PDF, choose the pages and the pace, and press Start.

Needs `uv`, `mutool` (mupdf-tools), `ffmpeg`, the [StarkTTS](../StarkTTS) project beside this one for the voice, and at least one teacher that is signed in.

## Teachers

ChatGPT (`codex`) is the default. Claude, Antigravity, Gemini and free OpenRouter models can be chosen instead. Only free use is possible: command line tools get no API keys, so they use the account you are signed in to, and OpenRouter gets only models ending in `:free`. Turn off paid extra usage in your own accounts if you have it: the app cannot see that setting.

When a teacher is busy or at its limit, the lecture stops and lets you choose another one. Finished pages are kept and not asked for again.

## Keys

| Key | Does |
|---|---|
| Space | Play or pause |
| ← → | Previous or next step |
| Shift + ← → | Previous or next page |
| R | Repeat the step |
| H | Highlight the step, or take the highlight away |
| C | Keep the step as a revision card. Again to change the card |
| M | Mute |
| Z | Zoom in and follow the lecture |

Click any part of the page to jump to where it is explained. Drag over any part to highlight it or keep it as a card with a picture.

## Revision

Cards come back after a growing number of days, by the same rules as [StarkStudy](../StarkStudy). In a session, Space shows the answer, 1 to 4 say how well you knew it, and P shows where the card comes from. Forgotten cards return in the same session.

"Take cards to StarkStudy" saves a file for StarkStudy's `content/incoming/`. Build the pack there with `node scripts/build-pack.mjs`. That repository is public, so anything pushed to it can be read by anyone.

Removing a PDF also removes its cards and highlights.

## What leaves the computer

The page image and its text go to the teacher you chose. Finding the text, the voice and everything that is saved stay here, in `data/`.

## How it works

| File | Job |
|---|---|
| `app/render.py` | Draws pages and reads the text stored in the PDF |
| `app/lines.py` | Finds every line on the page with OCR and gives it a number |
| `app/engines.py` | Asks the teacher, who answers with line numbers and never with positions |
| `app/lecture.py` | Checks the answer, also that its figures are in the lines it names |
| `app/voice.py` | Writes out figures and records speech |
| `app/prepare.py` | Prepares the current page and the next two in the background |
| `app/clips.py` | Cuts out parts of a page and exports cards |
| `app/srs.py` | Decides when a card comes back |
| `app/store.py` | Documents, lectures, highlights, cards and your place, in SQLite |
| `app/server.py` | The web app, for this computer only |
| `app/prompts/` | How the teacher teaches, in plain text. Edits apply to the next page that is explained |

Tests: `PYTHONPATH= .venv/bin/pytest`
