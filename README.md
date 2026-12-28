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
- **Downloads as notes or a full study guide.** Export prepared pages as Markdown notes, or a complete **Study Guide** including your highlights, flashcards, and tutor Q&A log.
- **Builds the whole PDF in the background.** Every page is explained, recorded and stored lazily, with completion kept on each document — then it plays instantly, anytime, even offline.
- **Interactive Ask the Tutor.** Ask follow-up doubts on any page right beside the lecture (with quick-prompt chips like *Explain this simpler*, *Prelims trap?*, *Mains angle*). Conversations persist in SQLite, and any answer can be saved as a flashcard in one click.
- **Practice Quizzes.** Generate UPSC-style multiple-choice quizzes for any page using your free teacher model. Quizzes are cached offline, scored instantly with explanations, logged to your stats, and any question can be saved as a card.
- **Captain's Voyage Log.** Track your daily study streak, today's activity, cards due, mastered cards, average quiz score, and a 7-day activity spark chart right in the library.
- **Pirates of the Caribbean Theme.** Midnight sea & brass compass gold palette, serif nautical headings, custom compass emblem, tabbed tutor sidebar, and filterable **Treasure Chest** revision screen (`All`, `Due`, `Prelims`, `Mains`, `Both` + live search).
- **Costs nothing extra.** It uses the AI account you are already signed in to, and refuses paid API use. The free engines cannot even be given a paid model. See [docs/UPGRADE_OPTIONS.md](docs/UPGRADE_OPTIONS.md) (or click **Free vs Paid** in the app) for optional paid alternatives.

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

### Build the whole lecture, then watch anytime

Pressing **Start lecture** prepares lazily: the page you watch and the next two. **Build all** (on a document row, or **Build whole lecture in background** on the setup screen) instead works through your whole chosen range page by page in the background — explaining and recording each one — and stores everything as it goes. Every document row keeps its completion status from the moment of upload (`7 of 40 pages prepared (18%)`), in both paces, and it survives closing the app: a build interrupted by a restart, a limit, or Stop simply resumes from the first missing page. Prepared pages play instantly, with voice, at any time — no connection or teacher needed.


### Pin it to the Ubuntu dock

```bash
./scripts/install-desktop.sh
```

This installs a launcher and a desktop entry and pins **StarkRapidStudy** to the GNOME dock. After that, clicking the dock icon is all it takes: the launcher starts the local server only if it is not already running (its log is kept in `~/.local/state/starkrapidstudy/server.log`), then opens the app in its own Chrome window with no tabs or browser chrome. No terminal and no `./run.sh` needed. To remove it, delete `~/.local/bin/starkrapidstudy` and `~/.local/share/applications/com.stark.StarkRapidStudy.desktop` and unpin it from the dock.

### Voice

Speech is made on your own computer by [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M), through a separate project called StarkTTS. The app looks for it in the folder next to this one, or wherever `STARKTTS_DIR` points. StarkTTS is not published yet. Without it, lectures play as timed captions with no sound.

Lectures offer two voices, chosen per document (setup screen, or the Voice menu in the player): **Heart**, a warm expressive female voice, and **Michael**, a warm conversational male — the two that sounded most natural, closest in character to ChatGPT's Sol. Both use flowing delivery: sentences are grouped so intonation carries across them (isolating every sentence, or slowing the voice down, both sounded robotic when tested), at Kokoro's natural speed with breathing pauses between thought groups. Recordings are keyed by voice and delivery version: switching voice re-records the not-yet-played pages in the new voice and leaves the rest playable. `STARKTTS_VOICE` can name any other Kokoro voice as the default for new documents.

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
| `[` `]` `0` | Slower, faster, normal speed (0.5× to 3×) |
| `L` | Repeat this step forever |
| `T` | Hide or show the side panel |
| `F` | Full screen |
| `+` `-` | Bigger or smaller captions |
| `?` | Show all keys |

Click any part of the page to jump to where it is explained.

The **Options** menu in the player header holds the quieter choices: volume, how strongly the rest of the page is dimmed, caption size, repeating a step, and pausing at the end of each page instead of turning it automatically. All of them are remembered. The side panel lists every step on the page so you can jump straight to one, and **Notes** downloads everything prepared so far.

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

Over 100 tests use a pretend teacher and voice, so they need no account. `PYTHONPATH=` keeps out packages that other software, such as ROS, adds for a different Python version.
