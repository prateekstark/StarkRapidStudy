// Free vs Paid Alternatives comparison modal.
import { ask } from "./cards.js";
import { h } from "./kit.js";

const ROWS = [
  {
    area: "AI Teacher (Lectures, Q&A, Quizzes)",
    free: "Signed-in CLIs (Codex, Claude, Antigravity, Gemini) + free OpenRouter (:free), NVIDIA catalog, OpenCode (*-free). Strictly guarded — ₹0 extra.",
    paid: "OpenAI GPT-4o / o3 API, Anthropic Claude Sonnet 4.5 / Opus API, Google Gemini 2.5 Pro API, OpenRouter paid tier.",
    why: "No rate-limit juggling, guaranteed uptime for huge PDFs, faster batch builds (~$0.20–$1.50 per 100 pages depending on model).",
  },
  {
    area: "Voice / Text-to-Speech",
    free: "Local Kokoro via StarkTTS (Heart & Michael — private, offline, zero cost). Optional free alternatives: Piper TTS, Microsoft Edge TTS.",
    paid: "ElevenLabs, OpenAI TTS (gpt-4o-mini-tts), Cartesia Sonic, Deepgram Aura.",
    why: "Richer emotion, natural pauses, custom teacher voice cloning (~$1–$5 per 100 pages of narration).",
  },
  {
    area: "PDF Parsing & OCR",
    free: "MuPDF text extraction + local RapidOCR (fast, private, handles scanned mind maps well).",
    paid: "Mathpix OCR, LlamaParse, Google Document AI, Azure AI Document Intelligence.",
    why: "Better accuracy on dense multi-column scans, handwritten notes, complex tables & LaTeX formulas.",
  },
  {
    area: "Sync & Mobile Revision",
    free: "Local SQLite + one-click export to StarkStudy (free phone flashcards) or Markdown study guides.",
    paid: "Managed cloud sync, AnkiHub, Readwise Reader.",
    why: "Instant cross-device sync and automatic backups without manual file transfers.",
  },
];

export function showUpgrades() {
  ask((close) => [
    h("div", { class: "upgrades" },
      h("header", { class: "upgrades-head" },
        h("h2", {}, "Free Now · Optional Paid Upgrades"),
        h("button", { class: "button plain", type: "button", onclick: () => close(null) }, "Close")),
      h("p", { class: "hint" },
        "StarkRapidStudy is locked to free-only usage: CLI teachers get no API keys, and free API engines refuse paid models before sending a request. " +
        "Here is what you can upgrade later if you ever want faster builds, richer voices, or cloud sync."),
      h("div", { class: "upgrade-grid" },
        ROWS.map((r) => h("article", { class: "upgrade-card" },
          h("h3", {}, r.area),
          h("div", { class: "upgrade-row free" },
            h("span", { class: "pill free-pill" }, "Free (Current)"),
            h("p", {}, r.free)),
          h("div", { class: "upgrade-row paid" },
            h("span", { class: "pill paid-pill" }, "Paid Alternative"),
            h("p", {}, r.paid)),
          h("p", { class: "upgrade-why" }, r.why)))),
      h("div", { class: "row" },
        h("button", { class: "button main", type: "button", onclick: () => close(null) }, "Keep It Free for Now"))),
  ], "upgrades-dialog").catch(() => {});
}
