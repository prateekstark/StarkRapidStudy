// What surrounds every screen but the lecture: navigation, themes and search.
import { ask } from "./cards.js";
import { api, choices, h, icon, menu, saved } from "./kit.js";
import { showUpgrades } from "./upgrades.js";

const THEMES = [["voyage", "Voyage"], ["night", "Night"], ["paper", "Light"]];
export const theme = () => saved.get("theme", "voyage");

/** Titles have their own words in the voyage theme. Everything you click is named the same in all of them. */
const WORDS = {
  library: ["Library", "The Captain's Library"],
  revise: ["Revise", "Treasure Chest"],
  log: ["Today", "Voyage Log"],
};
export const word = (key) => WORDS[key][theme() === "voyage" ? 1 : 0];

export function themeChoice(after) {
  return choices("Theme", THEMES, theme(), (value) => {
    saved.set("theme", value);
    document.documentElement.dataset.theme = value;
    after?.();
  });
}

/** Start the server again, so changed code takes effect. */
async function restart(button) {
  button.disabled = true;
  button.textContent = "Restarting…";
  try { await api("/restart", { method: "POST" }); } catch { /* it may already be on its way out */ }
  for (let i = 0; i < 60; i++) { // up to 30 s for the fresh process to answer
    await new Promise((r) => setTimeout(r, 500));
    try { await api("/health"); location.reload(); return; } catch { /* not back yet */ }
  }
  button.disabled = false;
  button.textContent = "It did not come back. Start it with ./run.sh";
}

/** `here` is library or revise. Answers with the elements for the page. */
export function frame(here, main, due = 0) {
  const link = (key, href, label, extra) => h("a", { class: "button plain", href, "aria-current": here === key ? "page" : undefined }, label, extra);
  const again = h("button", { type: "button", "data-stay": "yes", title: "Pages already made stay, and preparing goes on where it stopped",
    onclick: () => restart(again) }, "Restart the app");
  return [h("header", { class: "nav" },
    h("a", { class: "brand", href: "#/" }, h("img", { src: "icon.svg", alt: "" }), h("span", {}, "StarkRapidStudy")),
    link("library", "#/", "Library"),
    link("revise", "#/revise", "Revise", due > 0 && h("span", { class: "count" }, due > 99 ? "99+" : String(due))),
    h("span", { class: "space" }),
    h("button", { class: "button find", type: "button", onclick: openSearch }, "Search your PDFs", h("kbd", {}, "Ctrl K")),
    menu(icon("settings"), "Look and app options", [
      h("div", { class: "set" }, "Theme", themeChoice(() => dispatchEvent(new Event("hashchange")))),
      h("hr"),
      h("button", { type: "button", onclick: showUpgrades }, "What is free, and paid options"),
      again,
    ])), main];
}

export function openSearch() {
  if (document.querySelector("dialog[open]")) return;
  let hits = [], at = 0, timer = 0, turn = 0;
  ask((close) => {
    const list = h("ol", { role: "listbox", "aria-label": "Results", id: "found" });
    const note = h("p", { role: "status" }, "Finds words in lectures, cards and the pages themselves.");
    const input = h("input", { type: "search", placeholder: "Search every PDF", "aria-label": "Search every PDF", "aria-controls": "found", autofocus: true,
      oninput: () => { clearTimeout(timer); timer = setTimeout(look, 140); },
      onkeydown: (event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault();
          if (hits.length) mark((at + (event.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length);
        } else if (event.key === "Enter" && hits[at]) { event.preventDefault(); list.children[at].firstChild.click(); }
      } });
    function mark(n) {
      at = n;
      [...list.children].forEach((li, i) => li.firstChild.setAttribute("aria-selected", String(i === n)));
      list.children[n]?.scrollIntoView({ block: "nearest" });
    }
    async function look() {
      const mine = ++turn, q = input.value.trim();
      try { hits = q.length > 1 ? await api(`/search?q=${encodeURIComponent(q)}`) : []; } catch (error) { note.textContent = error.message; note.hidden = false; return; }
      if (mine !== turn) return;
      note.hidden = hits.length > 0;
      note.textContent = q.length > 1 ? "Nothing found. Pages are searched once the app has read them, so prepare a PDF to search all of it." : "Finds words in lectures, cards and the pages themselves.";
      list.replaceChildren(...hits.map((hit) => h("li", {}, h("a", { role: "option", tabindex: "-1",
        href: `#/play/${hit.doc}/${hit.page}${hit.kind === "lecture" ? `/s${hit.step}` : ""}`, onclick: () => close(null) },
        h("strong", {}, hit.title), hit.text, h("span", {}, `${hit.name}, page ${hit.page}${hit.kind === "card" ? ", your card" : ""}`)))));
      mark(0);
    }
    return [input, note, list];
  }, "finder");
}
