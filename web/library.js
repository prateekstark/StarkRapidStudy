import { api, h, removeButton } from "./kit.js";

export async function library(root) {
  const message = h("p", { class: "error", role: "alert" });
  const list = h("ul", { class: "docs" });
  const input = h("input", { type: "file", accept: "application/pdf,.pdf", onchange: () => add(input.files[0]) });
  const label = h("strong", {}, "Add a PDF");
  const drop = h("label", { class: "drop" },
    h("div", {}, label, h("span", {}, "Drop it here, or click to choose a file.")), input);
  for (const name of ["dragover", "dragleave", "drop"]) {
    drop.addEventListener(name, (event) => {
      event.preventDefault();
      drop.classList.toggle("over", name === "dragover");
      if (name === "drop") add(event.dataTransfer.files[0]);
    });
  }

  let busy = false;
  async function add(file) {
    if (!file || busy) return;
    busy = true;
    message.textContent = "";
    label.textContent = `Adding ${file.name}…`;
    const body = new FormData();
    body.append("file", file);
    try {
      const doc = await api("/docs", { method: "POST", body });
      location.hash = `#/setup/${doc.id}`;
    } catch (error) {
      message.textContent = error.message;
      label.textContent = "Add a PDF";
      input.value = "";
    } finally {
      busy = false;
    }
  }

  function row(doc) {
    const open = `#/${doc.started ? "play" : "setup"}/${doc.id}`;
    const remove = removeButton(doc.cards ? `Remove PDF, lecture and ${doc.cards} ${doc.cards === 1 ? "card" : "cards"}?` : "Remove PDF and lecture?", async () => {
      try {
        await api(`/docs/${doc.id}`, { method: "DELETE" });
        item.remove();
      } catch (error) {
        message.textContent = error.message;
      }
    });
    const item = h("li", {},
      h("img", { class: "thumb", src: `/api/docs/${doc.id}/pages/${doc.first}.png`, alt: "", loading: "lazy" }),
      h("div", {}, h("h2", {}, doc.name),
        h("p", {}, doc.started ? `Stopped at page ${doc.page} of ${doc.pages}` : `${doc.pages} ${doc.pages === 1 ? "page" : "pages"}, not started`)),
      h("div", { class: "actions" }, remove,
        doc.due > 0 && h("a", { class: "button", href: `#/revise/${doc.id}` }, `Revise ${doc.due}`),
        doc.started && h("a", { class: "button", href: `#/setup/${doc.id}` }, "Change"),
        h("a", { class: "button main", href: open }, doc.started ? "Continue" : "Set up")));
    return item;
  }

  root.replaceChildren(h("main", { class: "sheet" },
    h("header", { class: "top" }, h("h1", {}, "What are you studying?"), h("a", { class: "button", href: "#/revise" }, "Revision")), drop, message, list));
  try {
    list.append(...(await api("/docs")).map(row));
  } catch (error) {
    message.textContent = error.message;
  }
}

export async function setup(root, id) {
  const [doc, engines] = await Promise.all([api(`/docs/${id}`), api("/engines")]);
  const number = (name) => h("input", { type: "number", name, min: "1", max: String(doc.pages), required: true, value: String(doc[name]), "aria-label": `${name} page` });
  const first = number("first"), last = number("last");
  const picture = h("img", { src: `/api/docs/${id}/pages/${doc.first}.png`, alt: "First page of the lesson" });
  first.addEventListener("change", () => {
    if (first.validity.valid) picture.src = `/api/docs/${id}/pages/${first.value}.png`;
  });
  const mode = (value, title, text) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "mode", value, checked: doc.mode === value }),
    h("span", {}, title, h("small", {}, text)));
  const engine = h("select", { name: "engine", id: "engine" }, engines.map((e) =>
    h("option", { value: e.id, selected: e.id === doc.engine, disabled: !e.installed }, e.installed ? e.label : `${e.label}, not installed`)));
  const message = h("p", { class: "error", role: "alert" });

  const form = h("form", { onsubmit: async (event) => {
    event.preventDefault();
    message.textContent = "";
    const data = new FormData(form);
    try {
      await api(`/docs/${id}`, { method: "PATCH", body: {
        first: Number(data.get("first")), last: Number(data.get("last")), engine: data.get("engine"), mode: data.get("mode") } });
      location.hash = `#/play/${id}`;
    } catch (error) {
      message.textContent = error.message;
    }
  } },
    h("fieldset", {}, h("legend", {}, "Pages"),
      h("div", { class: "range" }, first, "to", last, h("span", { class: "hint" }, `of ${doc.pages}`))),
    h("fieldset", {}, h("legend", {}, "Pace"),
      mode("quick", "Quick", "The main points of each page, in a minute or two."),
      mode("full", "Full", "Everything worth learning on each page.")),
    h("div", {}, h("label", { class: "label", for: "engine" }, "Teacher"), engine,
      h("small", { class: "hint" }, "Page images are sent to this service. It counts towards the limits of your own account.")),
    message,
    h("button", { class: "button main" }, doc.started ? "Continue lecture" : "Start lecture"));

  root.replaceChildren(h("main", { class: "sheet" },
    h("a", { class: "button plain", href: "#/" }, "All documents"),
    h("h1", {}, doc.name), h("div", { class: "setup" }, form, picture)));
}
