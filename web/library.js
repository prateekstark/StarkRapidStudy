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
    const range = doc.last - doc.first + 1;
    const done = doc.prepared?.[doc.mode] ?? 0;
    const build = doc.build;
    const shown = build ? build.done : done;
    const total = build ? build.total : range;
    const buildButton = build
      ? h("button", { class: "button", type: "button", title: "Stop building. Pages already made stay stored.",
          onclick: async () => { try { await api(`/docs/${doc.id}/build`, { method: "DELETE" }); refresh(); }
            catch (error) { message.textContent = error.message; } } }, "Stop building")
      : done < range && h("button", { class: "button", type: "button",
          title: `Build the whole range in the background (${doc.mode} pace), stored page by page`,
          onclick: async () => { try { await api(`/docs/${doc.id}/build`, { method: "POST", body: { mode: doc.mode } }); refresh(); }
            catch (error) { message.textContent = error.message; } } }, "Build all");
    const item = h("li", {},
      h("img", { class: "thumb", src: `/api/docs/${doc.id}/pages/${doc.first}.png`, alt: "", loading: "lazy" }),
      h("div", {}, h("h2", {}, doc.name),
        h("p", {}, doc.started ? `Stopped at page ${doc.page} of ${doc.pages}` : `${doc.pages} ${doc.pages === 1 ? "page" : "pages"}, not started`),
        h("div", { class: build ? "prog live" : "prog", role: "img", "aria-label": `${shown} of ${total} pages prepared`, title: `${shown} of ${total} pages prepared` },
          h("span", { style: `width:${total ? Math.round((shown / total) * 100) : 0}%` })),
        h("p", { class: "hint" }, build
          ? `Building whole lecture: ${build.done} of ${build.total} pages (${build.mode})${build.working ? ` — page ${build.working.page}, ${build.working.stage}, ${build.working.seconds}s` : ""}`
          : [`${done} of ${range} pages prepared (${total ? Math.round((done / total) * 100) : 0}%)`,
             doc.completion?.full?.done && doc.mode === "quick" ? `full: ${doc.completion.full.done}` : "",
             doc.completion?.quick?.done && doc.mode === "full" ? `quick: ${doc.completion.quick.done}` : ""].filter(Boolean).join(" · "))),
      h("div", { class: "actions" }, remove, buildButton,
        doc.due > 0 && h("a", { class: "button", href: `#/revise/${doc.id}` }, `Revise ${doc.due}`),
        done > 0 && h("a", { class: "button", href: `/api/docs/${doc.id}/transcript?mode=${doc.mode}` }, "Notes"),
        doc.started && h("a", { class: "button", href: `#/setup/${doc.id}` }, "Change"),
        h("a", { class: "button main", href: open }, doc.started ? "Continue" : "Set up")));
    return item;
  }

  let docs = [];
  let timer = 0;
  function renderList() {
    const q = search.value.trim().toLowerCase();
    list.replaceChildren(...docs.filter((d) => !q || d.name.toLowerCase().includes(q)).map(row));
    if (docs.some((d) => d.build) && !timer) {
      timer = setInterval(async () => {
        if (!document.contains(list)) { clearInterval(timer); timer = 0; return; }
        await refresh();
        if (!docs.some((d) => d.build)) { clearInterval(timer); timer = 0; }
      }, 3000);
    }
  }
  async function refresh() {
    try { docs = await api("/docs"); renderList(); }
    catch (error) { message.textContent = error.message; }
  }
  const search = h("input", { type: "search", placeholder: "Search documents…", "aria-label": "Search documents",
    oninput: () => renderList() });
  root.replaceChildren(h("main", { class: "sheet" },
    h("header", { class: "top" }, h("h1", {}, "What are you studying?"), h("a", { class: "button", href: "#/revise" }, "Revision")),
    drop, search, message, list));
  await refresh();
}

export async function setup(root, id) {
  const [doc, engines, voices] = await Promise.all([api(`/docs/${id}`), api("/engines"), api("/voices")]);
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
  const model = h("select", { name: "model", id: "model", "aria-label": "Model" });
  const engineNote = h("small", { class: "hint" });
  function fillModels() {
    const chosen = engines.find((e) => e.id === engine.value);
    const options = chosen?.models ?? [];
    model.replaceChildren(...options.map((m) => h("option", { value: m.id }, m.label)));
    const wanted = chosen?.id === doc.engine ? doc.model || chosen.default_model : chosen?.default_model;
    if (options.some((m) => m.id === wanted)) model.value = wanted;
    engineNote.textContent = `${chosen?.note ?? ""} Page images are sent to ${chosen?.host ?? "that service"}.`;
  }
  engine.addEventListener("change", fillModels);
  fillModels();
  const name = h("input", { type: "text", name: "name", value: doc.name, maxlength: "200", required: true, "aria-label": "Document name" });
  const message = h("p", { class: "error", role: "alert" });

  const form = h("form", { onsubmit: async (event) => {
    event.preventDefault();
    message.textContent = "";
    const data = new FormData(form);
    try {
      await api(`/docs/${id}`, { method: "PATCH", body: {
        name: data.get("name"), first: Number(data.get("first")), last: Number(data.get("last")),
        engine: data.get("engine"), model: data.get("model"), voice: data.get("voice"), effort: data.get("effort"), mode: data.get("mode") } });
      location.hash = `#/play/${id}`;
    } catch (error) {
      message.textContent = error.message;
    }
  } },
    h("div", {}, h("label", { class: "label", for: "doc-name" }, "Name"),
      Object.assign(name, { id: "doc-name" })),
    h("fieldset", {}, h("legend", {}, "Pages"),
      h("div", { class: "range" }, first, "to", last, h("span", { class: "hint" }, `of ${doc.pages}`))),
    h("fieldset", {}, h("legend", {}, "Pace"),
      mode("quick", "Quick", "The main points of each page, in a minute or two."),
      mode("full", "Full", "Everything worth learning on each page.")),
    h("div", {}, h("label", { class: "label", for: "engine" }, "Teacher"), engine,
      h("label", { class: "label", for: "model" }, "Model"), model, engineNote,
      h("label", { class: "label", for: "voice" }, "Voice"),
      h("select", { name: "voice", id: "voice" }, voices.map((v) => h("option", { value: v.id, selected: v.id === (doc.voice || "heart") }, v.label)),
        h("small", { class: "hint" }, "Heart is a warm female voice; Michael a warm male. Pages already recorded keep their voice; the rest are made in the chosen one."))),
    h("div", {}, h("label", { class: "label", for: "effort" }, "Thinking effort"),
      h("select", { name: "effort", id: "effort" },
        [["low", "Low — fastest, rougher explanations"], ["medium", "Medium — balanced (default)"], ["high", "High — deepest thinking, slowest"]]
          .map(([v, label]) => h("option", { value: v, selected: v === (doc.effort || "medium") }, label))),
      h("small", { class: "hint" }, "How hard the teacher reasons per page. Applies to ChatGPT, Claude, Antigravity and OpenRouter; OpenCode free models and Gemini choose their own.")),
    message,
    h("button", { class: "button main" }, doc.started ? "Continue lecture" : "Start lecture"),
    h("button", { class: "button", type: "button", onclick: async () => {
      message.textContent = "";
      const data = new FormData(form);
      try {
        await api(`/docs/${id}`, { method: "PATCH", body: {
          name: data.get("name"), first: Number(data.get("first")), last: Number(data.get("last")),
          engine: data.get("engine"), model: data.get("model"), voice: data.get("voice"), effort: data.get("effort"), mode: data.get("mode") } });
        await api(`/docs/${id}/build`, { method: "POST", body: { mode: data.get("mode") } });
        message.textContent = "Building the whole lecture in the background — pages are stored as they finish, and the library keeps the progress. You can watch what is ready at any time.";
      } catch (error) { message.textContent = error.message; }
    } }, "Build whole lecture in background"),
    h("p", { class: "hint" }, `Status is kept: quick ${doc.completion?.quick?.done ?? 0} of ${doc.completion?.quick?.total ?? doc.last - doc.first + 1} pages (${doc.completion?.quick?.pct ?? 0}%), full ${doc.completion?.full?.done ?? 0} (${doc.completion?.full?.pct ?? 0}%)${doc.build ? ` — building ${doc.build.mode} now` : ""}.`));

  root.replaceChildren(h("main", { class: "sheet" },
    h("a", { class: "button plain", href: "#/" }, "All documents"),
    h("h1", {}, doc.name), h("div", { class: "setup" }, form, picture)));
}
