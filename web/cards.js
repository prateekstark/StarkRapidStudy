// Dialogs for cards: writing one, and showing where it comes from.
import { api, h, spotlight, svg } from "./kit.js";

/** Open a dialog and answer with what it was closed with, or null. */
export function ask(content, name) {
  return new Promise((resolve) => {
    let result = null;
    const box = h("dialog", { class: name, onclose: () => { box.remove(); resolve(result); },
      onclick: (event) => { if (event.target === box) box.close(); } });
    box.append(...content((value) => { result = value; box.close(); }));
    document.body.append(box);
    box.showModal();
  });
}

/** Write or change a card. `picture` is an element that shows the kept part of the page. */
export function writeCard({ title, q = "", a = "", picture = null }) {
  return ask((close) => {
    const question = h("textarea", { name: "q", rows: "2", required: true, maxlength: "5000", placeholder: "What should you be able to recall?" });
    const answer = h("textarea", { name: "a", rows: "4", maxlength: "5000" });
    question.value = q;
    answer.value = a;
    const form = h("form", { method: "dialog", onsubmit: (event) => {
      event.preventDefault();
      if (!question.value.trim()) return question.focus();
      close({ q: question.value.trim(), a: answer.value.trim() });
    }, onkeydown: (event) => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) form.requestSubmit(); } },
      h("h2", {}, title),
      h("label", {}, "Question", question),
      picture && h("div", { class: "kept" }, picture),
      h("label", {}, picture ? "Answer, shown with the picture" : "Answer", answer),
      h("div", { class: "row" }, h("button", { class: "button main" }, "Save card"),
        h("button", { class: "button", type: "button", onclick: () => close(null) }, "Cancel"),
        h("small", { class: "hint" }, "Ctrl + Enter saves")));
    return [form];
  }, "write");
}

/** Show the page a card or highlight comes from, with its place lit up. */
export function showPlace(item, doc) {
  const inLesson = item.page >= doc.first && item.page <= doc.last;
  return ask((close) => [
    h("header", {}, h("h2", {}, `${doc.name}, page ${item.page}`),
      inLesson && "q" in item && h("a", { class: "button", href: `#/play/${item.doc}/${item.page}/${item.id ?? `s${item.step}`}`, onclick: () => close(null) }, "Open the lecture here"),
      h("button", { class: "button", type: "button", onclick: () => close(null) }, "Close")),
    h("div", { class: "place" }, h("img", { src: `/api/docs/${item.doc}/pages/${item.page}.png`, alt: `Page ${item.page}` }),
      svg("svg", { viewBox: "0 0 1000 1000", preserveAspectRatio: "none" }, spotlight(item.boxes))),
  ].filter(Boolean), "where-from");
}

/** Change a saved card. Answers with the new card, or null. */
export async function changeCard(card) {
  const picture = card.picture && h("img", { src: `/api/cards/${card.id}/picture.png`, alt: "The kept part of the page" });
  const text = await writeCard({ title: "Change card", q: card.q, a: card.a, picture });
  return text && api(`/cards/${card.id}`, { method: "PATCH", body: text });
}
