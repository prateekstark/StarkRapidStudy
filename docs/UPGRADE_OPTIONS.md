# Free Setup & Optional Paid Alternatives

StarkRapidStudy is intentionally **100% free** out of the box:
- Command-line teachers (`codex`, `claude`, `agy`, `gemini`) receive **no API keys** in their environment, so they cannot trigger paid API billing.
- Free API engines (`openrouter`, `opencode`, `nvidia`) double-check every model name against their free allowlist both when selected and immediately before sending a request.
- Speech (`Kokoro` via StarkTTS), OCR (`RapidOCR`), PDF rendering (`MuPDF`), storage (`SQLite`), quizzes, tutor Q&A history, and revision cards all run locally on your machine.

If you ever outgrow free rate limits or want higher quality, speed, or cloud sync, here are practical paid upgrades for each layer.

## 1. AI Teachers (Lectures, Ask Tutor Q&A, Page Quizzes)

| Tier | Option | Typical Cost (per 100 PDF pages) | Notes |
|---|---|---|---|
| **Free (built in)** | ChatGPT (`codex`), Claude (`claude`), Antigravity (`agy`), Gemini (`gemini`) CLIs | $0 extra | Uses your existing signed-in plan. No API key passed. |
| **Free (built in)** | OpenRouter (`:free`), NVIDIA (`build.nvidia.com` vision catalog), OpenCode (`*-free`) | $0 | Automatic rate-limit fallback across listed free models. |
| **Paid alternative** | OpenAI API (`gpt-4o-mini` / `gpt-4o` / `o3`) | ~$0.15 – $1.50 | Fast, reliable structured JSON, no CLI overhead. |
| **Paid alternative** | Anthropic API (`claude-sonnet-4-5` / `claude-opus`) | ~$0.40 – $2.00 | Best-in-class teaching clarity, nuance, and diagram reading. |
| **Paid alternative** | Google Gemini API (`gemini-2.5-flash` / `gemini-2.5-pro`) | ~$0.08 – $0.80 | Very cheap high-speed vision processing for large PDFs. |
| **Paid alternative** | OpenRouter Paid Models | Pay-as-you-go | One API key to switch across top vision models with high uptime. |

## 2. Voice / Text-to-Speech

| Tier | Option | Typical Cost | Notes |
|---|---|---|---|
| **Free (built in)** | Kokoro-82M via StarkTTS (`heart` / `michael`) | $0 | Runs offline on CPU, warm natural delivery, completely private. |
| **Free alternative** | Piper TTS / Microsoft Edge TTS | $0 | Very fast on low-power laptops; Edge TTS requires internet. |
| **Paid alternative** | OpenAI TTS (`gpt-4o-mini-tts`) | ~$0.50 – $1.50 / 100 pages | Very natural phrasing, controllable teaching tone. |
| **Paid alternative** | ElevenLabs | ~$3 – $10 / 100 pages | Studio-quality emotion and custom cloned teacher voices. |
| **Paid alternative** | Cartesia Sonic / Deepgram Aura | ~$0.50 – $2 / 100 pages | Ultra-low latency if you ever want live spoken Q&A. |

## 3. PDF Parsing & OCR

| Tier | Option | Typical Cost | Notes |
|---|---|---|---|
| **Free (built in)** | MuPDF + RapidOCR | $0 | Fast, local, works great on printed PDFs and scanned mind maps. |
| **Paid alternative** | Mathpix OCR | ~$0.40 – $1.00 / 100 pages | Best for STEM equations, LaTeX, and dense tables. |
| **Paid alternative** | LlamaParse / Google Document AI / Azure Doc Intelligence | ~$0.30 – $1.50 / 100 pages | Stronger layout extraction for noisy multi-column scans. |

## 4. Revision Sync & Mobile Companion

| Tier | Option | Typical Cost | Notes |
|---|---|---|---|
| **Free (built in)** | Local SQLite + export to StarkStudy / Markdown Study Guide | $0 | Full ownership of your cards, highlights, and tutor Q&A. |
| **Free alternative** | Anki (desktop + AnkiDroid) | $0 | Mature spaced repetition ecosystem (iOS app is paid once). |
| **Paid alternative** | AnkiHub / Readwise Reader | ~$5 – $10 / month | Automatic cloud sync, collaborative decks, and mobile polish. |

## Recommended Upgrade Path (When Needed)

1. **Stay completely free** while your daily page volume fits in your signed-in CLI or free API quotas.
2. **First paid upgrade if you hit limits:** A small pay-as-you-go key on **Gemini 2.5 Flash** or **GPT-4o-mini** (~$1 lasts hundreds of pages) strictly for fast background whole-PDF builds.
3. **Second upgrade if voice matters most:** **OpenAI TTS** or **ElevenLabs** for studio-grade narration.
