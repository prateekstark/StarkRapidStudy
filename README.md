# StarkRapidStudy

**Turns a PDF into a lecture, and the lecture into something you remember.** An AI teacher explains each page aloud while the part it is talking about lights up. Read it instead when you are in a hurry, test yourself, and get back only what you missed.

![A mind map with one branch lit up, next to the spoken explanation](docs/player.png)

It also works on pages that are only pictures, such as mind maps and scans. The page above has no text in its PDF at all. Try it yourself with [docs/sample.pdf](docs/sample.pdf).

## What it does

**Go through a PDF**

- **Listen.** Each page becomes a few short steps, spoken and captioned. The lines being explained light up.
- **Read.** The whole explanation of a page at once, with the light following where you are. The fastest way through.
- **Two paces.** Quick gives the main points of a page. Full covers everything worth learning.
- **Ask** about the page beside the lecture. Answers stay stored and can become cards.

**Make it stay**

- **Test me.** Every lecture step comes with a question. Answer from memory, for a page, a range or the whole PDF. Only what you miss becomes a card.
- **Cheat sheet.** Every fact worth remembering from a PDF on one page. Hide the figures and recall them one by one, or print it.
- **Revise.** Cards come back after growing gaps. New ones arrive a few a day, so a big PDF does not bury you.
- **Exam questions.** The teacher writes UPSC-style multiple-choice questions about a page.
- **Highlight** or keep any step with one key, or drag over any part of a page.

**Find it again**

- **Search** every PDF with `Ctrl K`: lectures, cards and the pages themselves. A result opens at the exact step.

![Reading: the explanation of a page beside it](docs/read.png)

Anything the AI adds is shown under "Not in the PDF". Figures that are not in the lines it points to are flagged. It uses accounts you already have or free models, and refuses paid ones.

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
| Gemini | `gemini` | Did not answer on the test computer |
| OpenRouter | `OPENROUTER_API_KEY` | Only models ending in `:free`, which were often busy |
| NVIDIA | `NVIDIA_API_KEY` | Free vision models from build.nvidia.com, checked to see the page; Super VL is the default |
| OpenCode | `opencode` | Only free models (`*-free`, or OpenRouter `:free` through OpenCode); Muse Ember did a full page in ~40 s, but the free allowance is small and runs out |

Every teacher runs on a plan you already have or at zero price. Command line teachers get no API keys, so they cannot fall back to paid API billing. OpenRouter, OpenCode and NVIDIA are checked twice — when you pick a model and again before anything is sent — and a model outside the free list is refused. NVIDIA lists only models that can see the page image, and its key stays on your computer; a free one is at build.nvidia.com, set as `NVIDIA_API_KEY` in the environment or in `~/.config/secrets/api-keys.env`. When a busy NVIDIA or OpenCode model reports its limit, the next free one on the list is tried (verified live: DeepSeek answered while Muse Ember was capped, and Muse Ember worked again minutes later — the limits are per model, with short windows). OpenCode runs with every tool denied except reading the folder that holds only that page's image, so instructions hidden in a PDF cannot make it run anything.

You can also choose **thinking effort** per document — Low (fastest, rougher), Medium (balanced, default) or High (deepest, slowest). It is passed to ChatGPT, Claude, Antigravity, OpenRouter and NVIDIA's Super VL (as its reasoning mode: none, low or high); OpenCode's free models, Gemini and the other NVIDIA models choose their own effort, so the setting is noted but not applied there. Generation is one page at a time in the background, and the player always says what the teacher is doing right now (reading, explaining, how many seconds — and if it is busy with another document's page, it says so instead of a bare “waiting”). Each page is logged with its engine, model and effort in the server log.

After choosing a teacher you can also choose its model: your account's default, or for Claude `sonnet`/`opus`/`haiku`/`fable`, for Gemini `auto`/`gemini-2.5-pro` and its flash models, and for the free engines any of their free models OpenCode currently offers. Commercial app plans (ChatGPT, Claude Pro, Gemini Pro and the like) are used through their own signed-in command line tools, never through an API key.

OpenCode's free list leads with the popular models: **Muse Ember** (the default), **DeepSeek** V4.1 Flash, **Nemotron** 3.5 Super VL and Lightning, MiMo, Hy4, and OpenRouter's free Nemotron and Gemma — every one of them checked to be free before it can be picked. If one free model is busy or rate-limited upstream, OpenRouter falls through to the next free model on its own. (One setting matters here: OpenCode is allowed to *read* the folder holding the page, and denied everything else. Denying read as well makes OpenCode's free gateway reject lecture-sized requests outright — with read allowed, Muse Ember explains a full page in well under a minute.)

Then:

```bash
git clone https://github.com/prateekstark/StarkRapidStudy.git
cd StarkRapidStudy
./run.sh
```

The first start downloads about 150 MB of Python packages, which take up 420 MB. The app then opens at http://127.0.0.1:8460. Add a PDF, choose the pages and the pace, and press **Start lecture**. The first page takes up to a minute. After that, two pages are always prepared ahead.

### Prepare a whole PDF

A lecture is prepared as you go: the page you are on and the next two. **Prepare every page** does the whole range in the background and stores each page as it is finished. Those pages then open at once, without internet or a teacher.

Closing the app loses nothing: it goes on with the first missing page next time. When a teacher reaches its limit, the app tries again by itself every 30 minutes, or you choose another teacher on the spot.

### Install it as an Ubuntu app

```bash
./scripts/install-desktop.sh
```

This builds `dist/starkrapidstudy_1.0.0_all.deb`, installs it with `apt` (it asks for your password), and pins **StarkRapidStudy** to the dock. The app has its own window and needs no browser or terminal. Lectures you made from this folder stay in `data/`, and the installed app uses the same ones. Run the script again after changing the code.

**Lock me in** locks the computer to StarkRapidStudy for 25 to 180 minutes. The app then runs alone on its own virtual terminal, inside the [cage](https://github.com/cage-kiosk/cage) kiosk compositor. Your desktop keeps running, out of reach, until the time is up or you type the sentence to leave early. Restarting the computer always ends a locked session.

| | |
|---|---|
| Lectures, cards and Python packages | `~/.local/share/starkrapidstudy/` |
| Server log | `~/.local/state/starkrapidstudy/server.log` |
| Stop preparing lectures | `starkrapidstudy --stop` (closing the window does not stop it) |
| Remove the app | `sudo apt remove starkrapidstudy` (your lectures stay) |

It needs Ubuntu with systemd, and `uv`. The package holds no PDFs, lectures or keys.

### Voice

Speech is made on your own computer by [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), through a separate project called StarkTTS. The app looks for it in the folder next to this one, or wherever `STARKTTS_DIR` points. The installed app looks in `~/.local/share/starkrapidstudy/StarkTTS`, which the install script links for you. StarkTTS is not published yet. Without it, lectures play as timed captions with no sound.

Lectures offer two voices, chosen per document (setup screen, or the Voice menu in the player): **Heart**, a warm expressive female voice, and **Michael**, a warm conversational male — the two that sounded most natural, closest in character to ChatGPT's Sol. Both use flowing delivery: sentences are grouped so intonation carries across them (isolating every sentence, or slowing the voice down, both sounded robotic when tested), at Kokoro's natural speed with breathing pauses between thought groups. Recordings are keyed by voice and delivery version: switching voice re-records the not-yet-played pages in the new voice and leaves the rest playable. `STARKTTS_VOICE` can name any other Kokoro voice as the default for new documents.

## Keys

| In a lecture | |
|---|---|
| `Space` | Play or pause. When reading: next step |
| `←` `→` | Previous or next step |
| `Shift` + `←` `→` | Previous or next page |
| `V` | Listen or read |
| `P` | All pages, with what you have studied |
| `H` | Highlight the step, or take the highlight away |
| `C` | Keep the step as a card. Again to change the card |
| `Z` | Zoom in and follow the lecture |
| `R` `L` | Repeat the step, or repeat it again and again |
| `[` `]` `0` | Slower, faster, normal speed (0.5× to 3×) |
| `M` | Mute |
| `T` `F` | Side panel, full screen |
| `+` `-` | Bigger or smaller text |
| `Ctrl` + `K` | Search every PDF, on any screen |
| `?` | Show all keys |

Click any part of the page to jump to where it is explained. The options button at the top right holds pace, teacher, voice, theme, darkness around the explained part, volume and text size.

| In revision | |
|---|---|
| `Space` | Show the answer |
| `1` to `4` | Again, Hard, Good, Easy |
| `P` | Show where the card comes from |

In Test me, `1` means you missed it and `2` that you knew it.

## Themes

**Voyage** (deep sea and brass, the default), **Night** and **Light**. Choose one with the button at the top right.

![The library in the Voyage theme](docs/library.png)

## Revision

![The revision screen with three cards and a highlight](docs/revision.png)

Cards follow the same timing rules as [StarkStudy](https://github.com/prateekstark/StarkStudy), a flashcard app for the phone. Forgotten cards come back in the same session. At most 20 new cards arrive a day; change the number at the bottom of the Revise screen.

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
| `app/study.py` | Cheat sheet, Test me and search, all from stored lectures |
| `app/tutor.py` | Questions to the teacher, and exam questions |
| `app/clips.py`, `app/srs.py` | Cards, and when they come back |
| `app/store.py` | Everything that is saved, in SQLite |
| `app/server.py` | The web app |
| `app/prompts/` | How the teacher teaches, in plain text |
| `web/` | The screens, in plain JavaScript with nothing to build |
| `desktop/` | The Ubuntu window, the locked session and the package |

**To change how it teaches,** edit [app/prompts/teacher.md](app/prompts/teacher.md). It is written for the Indian civil services exam (UPSC). The change applies to pages that have not been explained yet.

**To add a teacher,** write a function in `app/engines.py` that takes a page and returns JSON, and add it to `ENGINES`.

## Tests

```bash
PYTHONPATH= uv run pytest
```

More than 150 tests use a pretend teacher and voice, so they need no account. `tests/test_screens.py` opens every screen in a real Chrome and uses it; without Chrome those tests are skipped. `PYTHONPATH=` keeps out packages that other software, such as ROS, adds for a different Python version.
