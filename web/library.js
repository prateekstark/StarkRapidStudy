import { api, h, icon, many, menu, removeButton, spoken } from "./kit.js";
import { frame, word } from "./shell.js";

const PACE = { quick: "Quick", full: "Full" };

/** Two lengths in one bar: how much is prepared, and how much of it was studied. */
function bars(doc) {
  const total = doc.last - doc.first + 1;
  const ready = doc.prepared[doc.build?.mode ?? doc.mode];
  const text = `${ready} of ${many(total, "page")} prepared, ${doc.studied} studied`;
  return h("div", { class: "bar2", role: "img", "aria-label": text, title: text },
    h("i", { style: `width:${(100 * ready) / total}%` }), h("i", { style: `width:${(100 * doc.studied) / total}%` }));
}

function today(stats) {
  const { streak, today: now, totals, week } = stats;
  const most = Math.max(1, ...week.map((d) => d.total));
  const done = [now.pages && many(now.pages, "page"), now.cards && many(now.cards, "card"), now.quizzes && many(now.quizzes, "quiz", "quizzes"),
    now.questions && many(now.questions, "question")].filter(Boolean);
  const name = (day) => new Date(`${day}T12:00:00`).toLocaleDateString(undefined, { weekday: "narrow" });
  return h("section", { class: "today" }, h("h2", {}, word("log")),
    h("p", {}, done.length ? `Done today: ${done.join(", ")}.` : streak ? `Study something today to make it ${many(streak + 1, "day")} in a row.` : "Finish a page to start a streak.",
      streak > 0 && done.length > 0 && ` ${many(streak, "day")} in a row.`),
    totals.due > 0 ? h("a", { class: "button main", href: "#/revise" }, `Revise ${many(totals.due, "card")}`)
      : h("p", {}, totals.cards ? "No cards are waiting." : "Cards you miss in Test me come back here."),
    h("div", { class: "week", role: "img", "aria-label": `Last seven days: ${week.map((d) => d.total).join(", ")} things studied` },
      week.map((d) => h("div", { title: `${d.day}: ${d.total} studied` }, h("i", { class: d.total ? "on" : "", style: `height:${d.total ? Math.max(20, (100 * d.total) / most) : 0}%` }), name(d.day)))));
}

export async function library(root) {
  let docs = [], stats = null, engines = [], timer = 0, gone = false, wanted = "";
  const message = h("p", { class: "error", role: "alert" });
  const attempt = async (work) => {
    message.textContent = "";
    try { await work(); await refresh(); } catch (error) { message.textContent = error.message; }
  };

  let adding = false;
  async function add(file) {
    if (!file || adding) return;
    adding = true;
    message.className = "hint";
    message.textContent = `Adding ${file.name}…`;
    const body = new FormData();
    body.append("file", file);
    try {
      const doc = await api("/docs", { method: "POST", body });
      location.hash = `#/setup/${doc.id}`;
    } catch (error) {
      message.className = "error";
      message.textContent = error.message;
    } finally {
      adding = false;
    }
  }
  const input = h("input", { class: "file", id: "pdf", type: "file", accept: "application/pdf,.pdf", onchange: () => { add(input.files[0]); input.value = ""; } });

  const cover = (doc, page) => h("span", { class: "cover" }, h("img", { src: `/api/docs/${doc.id}/pages/${page}.png`, alt: "", loading: "lazy" }));
  const anyReady = (doc) => doc.prepared.quick + doc.prepared.full > 0;

  function resume(doc) {
    const { progress } = doc;
    const left = progress.remaining_seconds && `${progress.exact ? "" : "about "}${spoken(progress.remaining_seconds)} of listening left`;
    return h("section", { class: "resume" },
      h("a", { class: "cover", href: `#/play/${doc.id}`, "aria-label": `Continue ${doc.name}` }, h("img", { src: `/api/docs/${doc.id}/pages/${doc.page}.png`, alt: "" })),
      h("div", {}, h("h2", {}, doc.page_title || doc.name),
        h("p", {}, `${doc.page_title && doc.page_title !== doc.name ? `${doc.name}, page` : "Page"} ${doc.page} of ${doc.last}`),
        bars(doc),
        h("p", { class: "hint" }, [`${doc.studied} of ${many(doc.last - doc.first + 1, "page")} studied`, left].filter(Boolean).join(", ")),
        h("div", { class: "row" }, h("a", { class: "button main", href: `#/play/${doc.id}` }, "Listen"),
          h("a", { class: "button", href: `#/read/${doc.id}` }, "Read"),
          anyReady(doc) && h("a", { class: "button", href: `#/test/${doc.id}` }, "Test me"),
          anyReady(doc) && h("a", { class: "button", href: `#/sheet/${doc.id}` }, "Cheat sheet"))));
  }

  function stopped(doc) {
    const { trouble } = doc;
    if (!trouble) return null;
    const label = engines.find((e) => e.id === trouble.engine)?.label ?? "The teacher";
    const why = { limit: `${label} is busy or at its limit.`, offline: "There is no internet connection.", signed_out: `${label} needs you to sign in.`, missing: `${label} is not installed.` }[trouble.kind] ?? trouble.message;
    const others = engines.filter((e) => e.installed && e.id !== trouble.engine);
    return h("div", { class: "stopped" }, h("span", { title: trouble.message }, `Stopped at page ${trouble.page}. ${why}${trouble.retry_in !== null ? ` Trying again in ${spoken(trouble.retry_in)}.` : ""}`),
      h("button", { class: "button", type: "button", onclick: () => attempt(() => api(`/docs/${doc.id}/retry`, { method: "POST" })) }, "Try now"),
      others.length > 0 && menu("Use another teacher", "Go on with another teacher", others.map((e) =>
        h("button", { type: "button", onclick: () => attempt(() => api(`/docs/${doc.id}`, { method: "PATCH", body: { engine: e.id } })) }, e.label))));
  }

  function row(doc) {
    const total = doc.last - doc.first + 1, ready = doc.prepared[doc.mode], { build } = doc;
    const state = build && !doc.trouble ? `Preparing ${PACE[build.mode].toLowerCase()} lectures: ${build.done} of ${many(build.total, "page")}${build.working ? `, page ${build.working.page} now` : ""}`
      : ready >= total ? `${total > 1 ? "All " : ""}${many(total, "page")} prepared` : ready ? `${ready} of ${many(total, "page")} prepared` : many(total, "page");
    const act = (label, title, work) => h("button", { type: "button", title, onclick: () => attempt(work) }, label);
    const item = h("li", {}, cover(doc, doc.first),
      h("div", {}, h("h3", {}, doc.name), h("p", {}, `${state}${doc.studied ? `, ${doc.studied} studied` : ""}`), (anyReady(doc) || build) && bars(doc)),
      h("div", { class: "row" },
        doc.due > 0 && h("a", { class: "button", href: `#/revise/${doc.id}` }, `Revise ${doc.due}`),
        h("a", { class: "button", href: `#/${doc.started ? "play" : "setup"}/${doc.id}` }, doc.started ? "Continue" : "Set up"),
        menu(icon("more"), `More for ${doc.name}`, [
          h("a", { href: `#/read/${doc.id}` }, "Read"),
          anyReady(doc) && h("a", { href: `#/test/${doc.id}` }, "Test me"),
          anyReady(doc) && h("a", { href: `#/sheet/${doc.id}` }, "Cheat sheet"),
          h("hr"),
          build ? act("Stop preparing", "Pages already made stay", () => api(`/docs/${doc.id}/build`, { method: "DELETE" }))
            : ready < total && act("Prepare every page", "In the background, one page after another", () => api(`/docs/${doc.id}/build`, { method: "POST", body: { mode: doc.mode } })),
          ready > 0 && h("a", { href: `/api/docs/${doc.id}/transcript?mode=${doc.mode}`, download: "" }, "Save notes"),
          ready > 0 && h("a", { href: `/api/docs/${doc.id}/transcript?mode=${doc.mode}&include=all`, download: "" }, "Save notes with cards and questions"),
          h("a", { href: `#/setup/${doc.id}` }, "Lesson settings"),
          h("hr"),
          removeButton(doc.cards ? `Also removes ${many(doc.cards, "card")}. Remove?` : "Remove PDF and lectures?", () => attempt(() => api(`/docs/${doc.id}`, { method: "DELETE" })), "Remove"),
        ])),
      stopped(doc));
    return item;
  }

  const list = h("ul", { class: "docs" });
  const top = h("div", {});
  const filter = h("input", { type: "search", placeholder: "Filter by name", "aria-label": "Filter by name", oninput: () => { wanted = filter.value.trim().toLowerCase(); drawList(); } });
  const drawList = () => list.replaceChildren(...docs.filter((d) => d.name.toLowerCase().includes(wanted)).map(row));

  function draw() {
    if (!docs.length) {
      root.replaceChildren(...frame("library", h("main", { class: "sheet" }, h("h1", {}, word("library")), h("p", { class: "lead" }, "Add a PDF and get it explained, page by page."),
        h("label", { class: "drop", for: "pdf" }, h("strong", {}, "Choose a PDF, or drop one here"), "It stays on this computer. Only the page being explained is sent to the teacher you pick."), input, message)));
      return;
    }
    const current = docs.find((d) => d.started);
    top.replaceChildren(...[current ? resume(current) : h("section", { class: "resume" }, h("a", { class: "cover", href: `#/setup/${docs[0].id}` }, h("img", { src: `/api/docs/${docs[0].id}/pages/1.png`, alt: "" })),
      h("div", {}, h("h2", {}, docs[0].name), h("p", {}, many(docs[0].pages, "page")), h("div", { class: "row" }, h("a", { class: "button main", href: `#/setup/${docs[0].id}` }, "Set up the lecture")))),
    stats && today(stats)].filter(Boolean));
    drawList();
    if (list.isConnected) return;
    top.className = "home";
    root.replaceChildren(...frame("library", h("main", { class: "sheet" }, h("h1", {}, word("library")), top,
      h("div", { class: "head" }, h("h2", { class: "part" }, "Your PDFs"),
        h("div", { class: "row" }, docs.length > 5 && filter, input, h("label", { class: "button", for: "pdf" }, "Add a PDF"))),
      message, list), stats?.totals.due));
  }

  async function refresh() {
    [docs, stats] = await Promise.all([api("/docs"), api("/stats").catch(() => null)]);
    if (gone) return;
    // Redrawing would close a menu the student has open.
    if (!root.querySelector("details.menu[open]")) draw();
    clearTimeout(timer);
    if (docs.some((d) => d.build || d.trouble)) timer = setTimeout(() => refresh().catch(() => {}), 3000);
  }

  const drag = (event) => {
    if (!event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    document.body.classList.toggle("dropping", event.type === "dragover");
    if (event.type === "drop") add(event.dataTransfer.files[0]);
  };
  for (const name of ["dragover", "dragleave", "drop"]) addEventListener(name, drag);
  await refresh();
  api("/engines").then((found) => { engines = found; if (!gone && docs.some((d) => d.trouble)) drawList(); }).catch(() => {});
  return () => {
    gone = true;
    clearTimeout(timer);
    document.body.classList.remove("dropping");
    for (const name of ["dragover", "dragleave", "drop"]) removeEventListener(name, drag);
  };
}

export async function setup(root, id) {
  const [doc, engines, voices] = await Promise.all([api(`/docs/${id}`), api("/engines"), api("/voices")]);
  const number = (name) => h("input", { type: "number", name, min: "1", max: String(doc.pages), required: true, value: String(doc[name]), "aria-label": `${name} page` });
  const first = number("first"), last = number("last");
  const picture = h("img", { src: `/api/docs/${id}/pages/${doc.first}.png`, alt: "First page of the lesson" });
  first.addEventListener("change", () => { if (first.validity.valid) picture.src = `/api/docs/${id}/pages/${first.value}.png`; });
  const pace = (value, title, text) => h("label", { class: "choice" },
    h("input", { type: "radio", name: "mode", value, checked: doc.mode === value }), h("span", {}, title, h("small", {}, text)));
  const pick = (name, label, options, note) => {
    const select = h("select", { name, id: name, onchange: tell }, options);
    return { select, field: h("div", {}, h("label", { class: "label", for: name }, label), select, note) };
  };

  const engineNote = h("small", { class: "hint" });
  const engine = pick("engine", "Teacher", engines.map((e) => h("option", { value: e.id, selected: e.id === doc.engine, disabled: !e.installed }, e.installed ? e.label : `${e.label}, not installed`)), engineNote);
  const model = pick("model", "Model", []);
  const effort = pick("effort", "Thinking effort", [["low", "Low: fastest, rougher"], ["medium", "Medium"], ["high", "High: deepest, slowest"]].map(([v, label]) => h("option", { value: v, selected: v === doc.effort }, label)),
    h("small", { class: "hint" }, "OpenCode's free models and Gemini decide this themselves."));
  const voice = pick("voice", "Voice", voices.map((v) => h("option", { value: v.id, selected: v.id === doc.voice }, v.label)),
    h("small", { class: "hint" }, "Steps already recorded in another voice are recorded again when you reach them."));
  const summary = h("span");
  function tell() { summary.textContent = [engine, model, voice].map((p) => p.select.selectedOptions[0]?.textContent).filter(Boolean).join(", "); }
  function fillModels() {
    const chosen = engines.find((e) => e.id === engine.select.value);
    model.select.replaceChildren(...(chosen?.models ?? []).map((m) => h("option", { value: m.id }, m.label)));
    const best = chosen?.id === doc.engine ? doc.model || chosen.default_model : chosen?.default_model;
    if (chosen?.models.some((m) => m.id === best)) model.select.value = best;
    engineNote.textContent = `${chosen?.note ?? ""} Page images are sent to ${chosen?.host ?? "that service"}.`;
    tell();
  }
  engine.select.addEventListener("change", fillModels);
  fillModels();

  const name = h("input", { type: "text", name: "name", id: "name", value: doc.name, maxlength: "200", required: true });
  const all = h("input", { type: "checkbox", name: "all", checked: Boolean(doc.build) });
  const message = h("p", { class: "error", role: "alert" });
  const form = h("form", { onsubmit: async (event) => {
    event.preventDefault();
    message.textContent = "";
    const data = new FormData(form), body = { first: Number(data.get("first")), last: Number(data.get("last")) };
    for (const key of ["name", "engine", "model", "voice", "effort", "mode"]) body[key] = data.get(key);
    try {
      await api(`/docs/${id}`, { method: "PATCH", body });
      if (all.checked) await api(`/docs/${id}/build`, { method: "POST", body: { mode: body.mode } });
      else if (doc.build) await api(`/docs/${id}/build`, { method: "DELETE" });
      location.hash = event.submitter?.value === "library" ? "#/" : `#/${event.submitter?.value ?? "play"}/${id}`;
    } catch (error) {
      message.textContent = error.message;
    }
  } },
    h("fieldset", {}, h("legend", {}, "Pages"), h("div", { class: "range" }, first, "to", last, h("span", { class: "hint" }, `of ${doc.pages}`))),
    h("fieldset", {}, h("legend", {}, "Pace"),
      pace("quick", "Quick", "The main points of each page, in a minute or two."), pace("full", "Full", "Everything worth learning on each page.")),
    h("label", { class: "row" }, all, h("span", {}, "Prepare every page now, in the background")),
    h("details", {}, h("summary", {}, "Teacher and voice: ", summary),
      h("div", {}, engine.field, model.field, voice.field, effort.field, h("div", {}, h("label", { class: "label", for: "name" }, "Name in the library"), name))),
    message,
    h("div", { class: "row" }, h("button", { class: "button main", value: "play" }, doc.started ? "Save and listen" : "Start listening"),
      h("button", { class: "button", value: "read" }, doc.started ? "Save and read" : "Start reading"),
      h("button", { class: "button plain", value: "library" }, "Save only")));

  root.replaceChildren(...frame("", h("main", { class: "sheet" }, h("h1", {}, doc.name), h("div", { class: "setup" }, form, picture))));
}
