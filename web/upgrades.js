// What the app uses for free, and what could be paid for instead.
import { ask } from "./cards.js";
import { h } from "./kit.js";

const ROWS = [
  ["The teacher", "The account you are signed in to (ChatGPT, Claude, Antigravity, Gemini), or free models from OpenRouter, NVIDIA and OpenCode.",
    "An API key for one of these, billed by use. No daily limits, so a long PDF is prepared in one go."],
  ["The voice", "Kokoro on this computer: private and offline.", "ElevenLabs, OpenAI or Cartesia voices, with more expression."],
  ["Reading the pages", "MuPDF and RapidOCR on this computer.", "Mathpix or Google Document AI, better with formulas and handwriting."],
  ["Cards on the phone", "Export to StarkStudy.", "A hosted service that keeps phone and computer the same by itself."],
];

export function showUpgrades() {
  ask((close) => [
    h("header", {}, h("h2", {}, "What is free, and paid options"), h("button", { class: "button", type: "button", onclick: () => close(null) }, "Close")),
    h("div", { class: "upgrades" },
      h("p", {}, "The app only uses free services and refuses paid models. Nothing here is switched on for you."),
      ROWS.map(([name, free, paid]) => h("section", {}, h("h3", {}, name), h("dl", {}, h("dt", {}, "Now"), h("dd", {}, free), h("dt", {}, "Paid"), h("dd", {}, paid))))),
  ], "upgrades-dialog");
}
