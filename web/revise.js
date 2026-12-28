import { api, h, removeButton } from "./kit.js";
import { changeCard, showPlace } from "./cards.js";

const GRADES = ["Again", "Hard", "Good", "Easy"];
const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;

function wait(ms) {
  if (ms < 3_600_000) return `${Math.max(1, Math.round(ms / 60_000))} min`;
  if (ms < 72_000_000) return many(Math.round(ms / 3_600_000), "hour", "hours");
  return many(Math.round(ms / 86_400_000), "day", "days");
}

export async function revise(root, only) {
  let stop = null; // ends a running session
  const path = only ? `/revision?doc=${encodeURIComponent(only)}` : "/revision";
  const message = h("p", { class: "error", role: "alert" });
  const attempt = async (work) => {
    message.textContent = "";
    try { return await work(); } catch (error) { message.textContent = error.message; return undefined; }
  };

  async function overview() {
    stop = null;
    const { due, cards, highlights, docs } = await api(path);
    const next = Math.min(...cards.map((c) => c.due));
    const status = due.length ? `${many(due.length, "card is", "cards are")} waiting in the chest.`
      : cards.length ? `All done for now. The next card returns in ${wait(next - Date.now())}.`
      : "Nothing kept yet. In a lecture, press C to keep a step as a card, click Save all cards, or drag over any part of the page.";

    let activeFilter = "all";
    const searchInput = h("input", { type: "search", placeholder: "Search cards & highlights…", "aria-label": "Search revision items", oninput: () => renderFiltered() });
    const cardsHost = h("div", {});
    const marksHost = h("div", {});
    const filters = [
      ["all", "All"],
      ["due", `Due (${due.length})`],
      ["prelims", "Prelims"],
      ["mains", "Mains"],
      ["both", "Both"],
    ];
    const filterButtons = filters.map(([key, label]) =>
      h("button", { class: "filter-chip", type: "button", "aria-pressed": String(key === activeFilter), onclick: () => {
        activeFilter = key;
        filterButtons.forEach((b, i) => b.setAttribute("aria-pressed", String(filters[i][0] === activeFilter)));
        renderFiltered();
      } }, label));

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
    const cardRow = (c) => row(c, [h("h2", {}, c.q), c.picture && h("img", { class: "clip", src: `/api/cards/${c.id}/picture.png`, alt: "", loading: "lazy" }),
      c.a && h("p", { class: "answer" }, c.a)].filter(Boolean), [c.tag && c.tag !== "none" ? c.tag.toUpperCase() : "", c.due <= Date.now() ? "waiting" : `back in ${wait(c.due - Date.now())}`].filter(Boolean).join(" · "));
    const markRow = (m) => row(m, [h("h2", { class: "marked" }, m.text || "Part of the page without text")]);

    function renderFiltered() {
      const q = searchInput.value.trim().toLowerCase();
      const filteredCards = [...cards].reverse().filter((c) => {
        if (activeFilter === "due" && c.due > Date.now()) return false;
        if (["prelims", "mains", "both"].includes(activeFilter) && c.tag !== activeFilter) return false;
        if (!q) return true;
        return (c.q || "").toLowerCase().includes(q) || (c.a || "").toLowerCase().includes(q) || (docs[c.doc]?.name || "").toLowerCase().includes(q);
      });
      const filteredMarks = [...highlights].reverse().filter((m) => {
        if (activeFilter !== "all") return false;
        if (!q) return true;
        return (m.text || "").toLowerCase().includes(q) || (docs[m.doc]?.name || "").toLowerCase().includes(q);
      });
      cardsHost.replaceChildren(...(filteredCards.length ? [
        h("section", {}, h("h3", {}, many(filteredCards.length, "card", "cards")), h("ul", { class: "kept-list" }, filteredCards.map(cardRow))),
      ] : cards.length ? [h("p", { class: "hint" }, "No cards match this filter.")] : []));
      marksHost.replaceChildren(...(filteredMarks.length ? [
        h("section", {}, h("h3", {}, many(filteredMarks.length, "highlight", "highlights")), h("ul", { class: "kept-list" }, filteredMarks.map(markRow))),
      ] : []));
    }

    const subject = h("select", { "aria-label": "Subject in StarkStudy" }, ["GS1", "GS2", "GS3", "GS4", "Essay"].map((s) => h("option", {}, s)));
    const written = cards.filter((c) => c.a).length;
    root.replaceChildren(h("main", { class: "sheet revision" },
      h("a", { class: "button plain", href: only ? "#/revise" : "#/" }, only ? "All Treasure" : "Captain's Library"),
      h("h1", {}, only ? `Treasure: ${docs[only].name}` : "Treasure Chest"),
      h("p", { class: "lead" }, status),
      ...[due.length > 0 && h("button", { class: "button main", type: "button", onclick: () => session(due, docs) }, "Start revising"),
        (cards.length > 0 || highlights.length > 0) && h("div", { class: "filter-row" }, searchInput, filterButtons),
        message,
        cardsHost,
        marksHost,
        written > 0 && h("section", { class: "export" }, h("h3", {}, "Take cards to StarkStudy"),
          h("p", {}, "Put the file in StarkStudy's content/incoming folder and build the pack there. Cards whose answer is only a picture stay here. The StarkStudy repository is public, so cards you push to it can be read by anyone."),
          h("div", { class: "row" }, subject, h("button", { class: "button", type: "button", onclick: () => attempt(async () => {
            const deck = await api(`/export/starkstudy?subject=${subject.value}${only ? `&doc=${encodeURIComponent(only)}` : ""}`);
            const url = URL.createObjectURL(new Blob([JSON.stringify(deck, null, 1)], { type: "application/json" }));
            h("a", { href: url, download: "rapidstudy-cards.json" }).click();
            setTimeout(() => URL.revokeObjectURL(url), 10_000);
          }) }, `Download ${many(written, "card", "cards")}`)))].filter(Boolean)));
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
        root.replaceChildren(h("main", { class: "sheet session" }, h("h1", {}, "Done"),
          h("p", { class: "lead" }, `You revised ${many(revised.size, "card", "cards")}.`),
          h("div", { class: "row" }, h("a", { class: "button main", href: "#/" }, "All documents"),
            h("button", { class: "button", type: "button", onclick: finish }, "See all cards"))));
        return;
      }
      root.replaceChildren(h("main", { class: "sheet session" },
        h("header", { class: "where" }, h("button", { class: "button plain", type: "button", onclick: finish }, "Stop"),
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
