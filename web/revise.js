import { api, choices, h, many, removeButton } from "./kit.js";
import { changeCard, showPlace } from "./cards.js";
import { frame, word } from "./shell.js";

const GRADES = ["Again", "Hard", "Good", "Easy"];

function wait(ms) {
  if (ms < 3_600_000) return `${Math.max(1, Math.round(ms / 60_000))} min`;
  if (ms < 72_000_000) return many(Math.round(ms / 3_600_000), "hour", "hours");
  return many(Math.round(ms / 86_400_000), "day", "days");
}

export async function revise(root, only) {
  let stop = null; // ends a running session
  const path = only ? `/revision?doc=${encodeURIComponent(only)}` : "/revision";
  const message = h("p", { class: "error", role: "alert" });
  const show = (main, due) => root.replaceChildren(...frame("revise", main, due));
  const attempt = async (work) => {
    message.textContent = "";
    try { return await work(); } catch (error) { message.textContent = error.message; return undefined; }
  };

  async function overview() {
    stop = null;
    const { due, cards, highlights, docs, new_per_day: perDay } = await api(path);
    const next = Math.min(...cards.map((c) => c.due));
    const later = cards.filter((c) => c.due <= Date.now()).length - due.length; // new cards kept for the next days
    const status = due.length ? `${many(due.length, "card is", "cards are")} waiting.${later ? ` ${many(later, "new card follows", "new cards follow")} on the next days.` : ""}`
      : later ? `Done for today. ${many(later, "new card follows", "new cards follow")} on the next days.`
      : cards.length ? `All done for now. The next card returns in ${wait(next - Date.now())}.`
      : "Nothing kept yet. Take a round of Test me: what you miss is kept here. In a lecture, C keeps the step you are on.";

    let activeFilter = "all";
    const searchInput = h("input", { type: "search", placeholder: "Search cards & highlights…", "aria-label": "Search revision items", oninput: () => renderFiltered() });
    const cardsHost = h("div", {});
    const marksHost = h("div", {});
    const waiting = new Set(due.map((c) => c.id));
    const filterButtons = choices("Which cards", [["all", "All"], ["due", "Waiting"], ["prelims", "Prelims"], ["mains", "Mains"]], activeFilter,
      (key) => { activeFilter = key; renderFiltered(); });

    const row = (item, body, extra) => {
      const el = h("li", {}, h("div", {}, ...body,
        h("p", {}, [docs[item.doc].name, `page ${item.page}`, extra].filter(Boolean).join(", "))),
        h("div", { class: "actions" },
          h("button", { class: "button plain", type: "button", onclick: () => showPlace(item, docs[item.doc]) }, "Show on page"),
          "q" in item && h("button", { class: "button plain", type: "button", onclick: async () => {
            if (await attempt(() => changeCard(item))) overview();
          } }, "Change"),
          removeButton("Remove for good?", () => attempt(async () => {
            await api(`/${"q" in item ? "cards" : "highlights"}/${item.id}`, { method: "DELETE" });
            await overview();
          }))));
      return el;
    };
    const cardRow = (c) => row(c, [h("h3", {}, c.q), c.picture && h("img", { class: "clip", src: `/api/cards/${c.id}/picture.png`, alt: "", loading: "lazy" }),
      c.a && h("p", { class: "answer" }, c.a)].filter(Boolean), waiting.has(c.id) ? "waiting" : c.due <= Date.now() ? "new, for a later day" : `back in ${wait(c.due - Date.now())}`);
    const markRow = (m) => row(m, [h("h3", { class: "marked" }, m.text || "Part of the page without text")]);

    function renderFiltered() {
      const q = searchInput.value.trim().toLowerCase();
      const filteredCards = [...cards].reverse().filter((c) => {
        if (activeFilter === "due" && !waiting.has(c.id)) return false;
        if (["prelims", "mains"].includes(activeFilter) && c.tag !== activeFilter && c.tag !== "both") return false;
        if (!q) return true;
        return (c.q || "").toLowerCase().includes(q) || (c.a || "").toLowerCase().includes(q) || (docs[c.doc]?.name || "").toLowerCase().includes(q);
      });
      const filteredMarks = [...highlights].reverse().filter((m) => {
        if (activeFilter !== "all") return false;
        if (!q) return true;
        return (m.text || "").toLowerCase().includes(q) || (docs[m.doc]?.name || "").toLowerCase().includes(q);
      });
      cardsHost.replaceChildren(...(filteredCards.length ? [
        h("section", {}, h("h2", { class: "part" }, many(filteredCards.length, "card")), h("ul", { class: "kept-list" }, filteredCards.map(cardRow))),
      ] : cards.length ? [h("p", { class: "hint" }, "No cards match this filter.")] : []));
      marksHost.replaceChildren(...(filteredMarks.length ? [
        h("section", {}, h("h2", { class: "part" }, many(filteredMarks.length, "highlight")), h("ul", { class: "kept-list" }, filteredMarks.map(markRow))),
      ] : []));
    }

    const subject = h("select", { "aria-label": "Subject in StarkStudy" }, ["GS1", "GS2", "GS3", "GS4", "Essay"].map((s) => h("option", {}, s)));
    const written = cards.filter((c) => c.a).length;
    const limit = h("input", { type: "number", min: "0", max: "500", value: String(perDay), id: "per-day", onchange: () => {
      if (limit.validity.valid && limit.value) attempt(async () => { await api("/preferences", { method: "PATCH", body: { new_per_day: Number(limit.value) } }); await overview(); });
    } });
    show(h("main", { class: "sheet revision" },
      h("h1", {}, only ? docs[only].name : word("revise")), only && h("p", {}, h("a", { href: "#/revise" }, "Cards from every PDF")),
      h("p", { class: "lead" }, status),
      ...[due.length > 0 && h("button", { class: "button main", type: "button", onclick: () => session(due, docs) }, "Start revising"),
        (cards.length > 0 || highlights.length > 0) && h("div", { class: "toolbar", style: "margin-top: 28px" }, searchInput, filterButtons),
        message,
        cardsHost,
        marksHost,
        written > 0 && h("section", { class: "export" }, h("h2", { class: "part" }, "Take cards to StarkStudy"),
          h("p", {}, "Put the file in StarkStudy's content/incoming folder and build the pack there. Cards whose answer is only a picture stay here. The StarkStudy repository is public, so cards you push to it can be read by anyone."),
          h("div", { class: "row" }, subject, h("button", { class: "button", type: "button", onclick: () => attempt(async () => {
            const deck = await api(`/export/starkstudy?subject=${subject.value}${only ? `&doc=${encodeURIComponent(only)}` : ""}`);
            const url = URL.createObjectURL(new Blob([JSON.stringify(deck, null, 1)], { type: "application/json" }));
            h("a", { href: url, download: "rapidstudy-cards.json" }).click();
            setTimeout(() => URL.revokeObjectURL(url), 10_000);
          }) }, `Download ${many(written, "card")}`))),
        cards.length > 0 && h("section", { class: "export" }, h("h2", { class: "part" }, "New cards a day"),
          h("p", {}, "So that keeping many cards at once does not bury you. Cards that come back do not count."), limit)].filter(Boolean)), due.length);
    renderFiltered();
    scrollTo(0, 0);
  }

  function session(due, docs) {
    const queue = [...due];
    const revised = new Set();
    let shown = false;
    let busy = false;

    function draw() {
      const card = queue[0];
      if (!card) {
        show(h("main", { class: "sheet session" }, h("h1", {}, "Done"),
          h("p", { class: "lead" }, `You revised ${many(revised.size, "card")}.`),
          h("div", { class: "row" }, h("a", { class: "button main", href: "#/" }, "All documents"),
            h("button", { class: "button", type: "button", onclick: finish }, "See all cards"))));
        return;
      }
      show(h("main", { class: "sheet session" },
        h("div", { class: "where" }, h("button", { class: "button plain", type: "button", onclick: finish }, "Stop"),
          h("span", {}, `${docs[card.doc].name}, page ${card.page}`), h("span", {}, `${queue.length} left`)),
        h("h1", {}, card.q),
        ...(shown ? [
          card.picture && h("img", { class: "clip", src: `/api/cards/${card.id}/picture.png`, alt: "The kept part of the page" }),
          card.a && h("p", { class: "answer" }, card.a),
          h("div", { class: "grades" }, GRADES.map((name, n) => h("button", { class: "button", type: "button", onclick: () => grade(n) }, name,
            h("small", {}, wait(card.waits[n]))))),
        ] : [h("button", { class: "button main", type: "button", onclick: reveal }, "Show answer")]).filter(Boolean),
        message,
        h("button", { class: "button plain", type: "button", onclick: () => showPlace(card, docs[card.doc]) }, "Show on page"),
        h("p", { class: "hint" }, shown ? "Keys: 1 to 4 to answer, P to see the page" : "Keys: Space for the answer, P to see the page")));
    }

    function reveal() {
      shown = true;
      draw();
    }

    async function grade(n) {
      if (busy || !shown) return;
      busy = true;
      const card = queue[0];
      const saved = await attempt(() => api(`/cards/${card.id}/grade`, { method: "POST", body: { grade: n } }));
      busy = false;
      if (!saved) return;
      queue.shift();
      revised.add(card.id);
      // Forgotten cards come round again before the session ends, now with the waits of a lapsed card.
      if (n === 0) queue.push({ ...saved, waits: [600_000, 86_400_000, 86_400_000, 3 * 86_400_000] });
      shown = false;
      draw();
    }

    function finish() {
      stop?.();
      attempt(overview);
    }

    function keys(event) {
      if (event.ctrlKey || event.metaKey || event.altKey || document.querySelector("dialog[open]") || !queue.length) return;
      const key = event.key.toLowerCase();
      if (event.target.closest("button, a, summary") && (key === " " || key === "enter")) return; // the key presses that button
      if (key === "p") showPlace(queue[0], docs[queue[0].doc]);
      else if (!shown && (key === " " || key === "enter")) reveal();
      else if (shown && "1234".includes(key)) grade(Number(key) - 1);
      else return;
      event.preventDefault();
    }
    addEventListener("keydown", keys);
    stop = () => { removeEventListener("keydown", keys); stop = null; };
    draw();
  }

  await overview();
  return () => stop?.();
}
