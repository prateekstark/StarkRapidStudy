// Test me: the questions that came with the lectures. Only the missed ones become cards.
import { api, h, many } from "./kit.js";
import { showPlace } from "./cards.js";
import { frame } from "./shell.js";

function shuffle(items) {
  const out = [...items];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

export async function recall(root, id, first, last) {
  const info = await api(`/docs/${id}/recall${first ? `?first=${first}&last=${last || first}` : ""}`);
  let stop = null;
  const show = (main) => root.replaceChildren(...frame("library", main));

  function choose() {
    stop?.();
    const pages = [...new Set(info.items.map((i) => i.page))];
    if (!pages.length) {
      return show(h("main", { class: "sheet session" }, h("h1", {}, "Nothing to test yet"),
        h("p", { class: "lead" }, "Questions come with the lectures, so a page has to be explained first."), h("a", { class: "button main", href: `#/play/${id}` }, "Open the lecture")));
    }
    const studied = info.items.filter((i) => info.studied.includes(i.page));
    const number = (name, value) => h("input", { type: "number", name, min: String(info.first), max: String(info.last), value: String(value), "aria-label": `${name} page`, onfocus: () => { form.elements.which.value = "range"; } });
    const which = (value, title, text, chosen, disabled) => h("label", { class: "choice" }, h("input", { type: "radio", name: "which", value, checked: chosen, disabled }), h("span", {}, title, h("small", {}, text)));
    const message = h("p", { class: "error", role: "alert" });
    const form = h("form", { class: "pick", onsubmit: (event) => {
      event.preventDefault();
      const data = new FormData(form), from = Number(data.get("from")), to = Number(data.get("to")), limit = Number(data.get("limit"));
      const pool = { studied, all: info.items, range: info.items.filter((i) => i.page >= from && i.page <= to) }[data.get("which")];
      if (!pool.length) { message.textContent = "None of those pages is explained yet."; return; }
      session(shuffle(pool).slice(0, limit || pool.length));
    } },
      h("fieldset", {}, h("legend", {}, "Which pages"),
        which("studied", "Pages you studied", studied.length ? many(studied.length, "question") : "None yet", studied.length > 0, !studied.length),
        which("range", "Pages in a range", h("span", { class: "range" }, number("from", Math.max(info.first, pages[0])), "to", number("to", Math.max(info.page, pages[0]))), !studied.length),
        which("all", "Everything prepared", `${many(info.items.length, "question")} from ${many(pages.length, "page")}`)),
      h("label", {}, h("legend", {}, "How many"), h("select", { name: "limit" }, [["10", "10 questions"], ["20", "20 questions"], ["40", "40 questions"], ["0", "All of them"]].map(([v, t]) => h("option", { value: v }, t)))),
      message, h("div", { class: "row" }, h("button", { class: "button main" }, "Start")));
    show(h("main", { class: "sheet session" }, h("h1", {}, "Test me"),
      h("p", { class: "lead" }, `Answer from memory. What you miss in ${info.name} is kept as a card and comes back in Revise.`), form));
  }

  function session(items) {
    stop?.();
    const missed = [], saving = [];
    let at = 0, shown = false, trouble = "";

    function draw() {
      const item = items[at];
      if (!item) return finish();
      show(h("main", { class: "sheet session" },
        h("div", { class: "where" }, h("span", {}, `${at + 1} of ${items.length}`), h("span", {}, `${item.heading}, page ${item.page}`),
          h("button", { class: "button plain", type: "button", onclick: () => (at ? finish() : choose()) }, "Stop")),
        h("h1", {}, item.q),
        ...(shown ? [h("p", { class: "answer" }, item.a),
          h("div", { class: "grades" }, h("button", { class: "button", type: "button", onclick: () => answer(false) }, "Missed it", h("small", {}, "keep as a card")),
            h("button", { class: "button", type: "button", onclick: () => answer(true) }, "Knew it", h("small", {}, "go on")))]
          : [h("button", { class: "button main", type: "button", onclick: reveal }, "Show answer")]),
        h("p", { class: "error", role: "alert" }, trouble),
        h("button", { class: "button plain", type: "button", onclick: () => showPlace(item, info) }, "Show on page"),
        h("p", { class: "hint" }, shown ? "Keys: 1 missed it, 2 knew it, P shows the page" : "Keys: Space shows the answer, P shows the page")));
    }

    function reveal() { shown = true; draw(); }

    function answer(knew) {
      const item = items[at];
      if (!knew) {
        missed.push(item);
        if (!item.kept) {
          item.kept = true;
          saving.push(api(`/docs/${id}/pages/${item.page}/cards/from-lecture`, { method: "POST", body: { mode: item.mode, steps: [item.step] } })
            .catch((error) => { item.kept = false; trouble = `A card was not kept. ${error.message}`; }));
        }
      }
      at++;
      shown = false;
      draw();
    }

    async function finish() {
      stop?.();
      const total = at;
      items.length = 0;
      await Promise.all(saving);
      api(`/docs/${id}/recall`, { method: "POST", body: { total } }).catch(() => {});
      show(h("main", { class: "sheet session" }, h("h1", {}, `You knew ${total - missed.length} of ${total}`),
        h("p", { class: "lead" }, missed.length ? "What you missed is in Revise now. It comes back until you know it." : "Nothing missed."),
        trouble && h("p", { class: "error" }, trouble),
        h("div", { class: "row" }, missed.length > 0 && h("button", { class: "button main", type: "button", onclick: () => session(shuffle(missed)) }, "Test the missed ones again"),
          h("a", { class: missed.length ? "button" : "button main", href: `#/play/${id}` }, "Open the lecture"),
          !first && h("button", { class: "button", type: "button", onclick: choose }, "Another round")),
        missed.length > 0 && h("ul", { class: "kept-list", style: "margin-top: 32px" }, missed.map((item) => h("li", {}, h("div", {}, h("h3", {}, item.q), h("p", { class: "answer" }, item.a), h("p", {}, `Page ${item.page}`)),
          h("div", { class: "actions" }, h("button", { class: "button plain", type: "button", onclick: () => showPlace(item, info) }, "Show on page")))))));
    }

    function keys(event) {
      if (event.ctrlKey || event.metaKey || event.altKey || document.querySelector("dialog[open]") || event.target.closest("input, select, textarea") || !items[at]) return;
      const key = event.key.toLowerCase();
      if (event.target.closest("button, a") && (key === " " || key === "enter")) return;
      if (key === "p") showPlace(items[at], info);
      else if (!shown && (key === " " || key === "enter")) reveal();
      else if (shown && (key === "1" || key === "2")) answer(key === "2");
      else return;
      event.preventDefault();
    }
    addEventListener("keydown", keys);
    stop = () => { removeEventListener("keydown", keys); stop = null; };
    draw();
  }

  if (first && info.items.length) session([...info.items]);
  else choose();
  return () => stop?.();
}
