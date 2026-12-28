import { ask, changeCard, writeCard } from "./cards.js";
import { api, boxRect, clock, h, icon, samePlace, spoken, spotlight, svg } from "./kit.js";

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3];
const PAUSE = 450; // ms between two steps
const TAGS = { prelims: "Prelims", mains: "Mains", both: "Prelims and Mains" };
const saved = {
  get: (name, other) => localStorage.getItem(`rapidstudy.${name}`) ?? other,
  set: (name, value) => localStorage.setItem(`rapidstudy.${name}`, value),
};

export async function player(root, id, stillHere, to = {}) {
  const [doc, engines, voices] = await Promise.all([api(`/docs/${id}`), api("/engines"), api("/voices")]);
  if (!stillHere()) return null;

  let page = doc.page;
  let step = doc.step;
  let aim = null; // the place of a card that the student came from
  if (to.page >= doc.first && to.page <= doc.last) {
    const marks = await api(`/docs/${id}/pages/${to.page}/marks`);
    if (!stillHere()) return null;
    aim = marks.cards.find((c) => c.id === to.card)?.boxes ?? null;
    if (to.page !== page) step = 0;
    page = to.page;
    history.replaceState(null, "", `#/play/${id}`); // a reload goes to where the student is then
  }
  let mode = doc.mode;
  let engine = doc.engine;
  let data = { status: "waiting" };
  let playing = true; // what the student asked for, even while a page is being prepared
  let ended = false;
  let speed = SPEEDS.includes(Number(saved.get("speed", 1))) ? Number(saved.get("speed", 1)) : 1;
  let muted = saved.get("muted", "no") === "yes";
  let volume = Math.min(1, Math.max(0, Number(saved.get("volume", 1)) || 0));
  if (!saved.get("volume")) volume = 1;
  let loopStep = saved.get("loop", "no") === "yes";
  let pausePage = saved.get("pausePage", "no") === "yes";
  let theater = saved.get("theater", "no") === "yes";
  let capScale = Math.min(1.4, Math.max(0.85, Number(saved.get("capScale", 1)) || 1));
  let dim = Math.min(0.9, Math.max(0.3, Number(saved.get("dim", 0.68)) || 0.68));
  let way = 1; // the direction to leave a skipped page: 1 or -1
  let visit = 0; // goes up with every page change, so late answers are ignored
  let pollTimer = 0;
  let stepTimer = 0;
  let clock = 0; // stands in for the voice when there is none
  let clockAt = 0;
  let pan = { x: 0, y: 0 }; // how far the student moved a zoomed page
  let loaded = ""; // the recording in the audio element

  const audio = new Audio();
  audio.preload = "auto";

  // ---------------------------------------------------------------- layout
  const picture = h("img", { alt: "", draggable: "false" });
  const dims = svg("g");
  const spots = svg("g", { class: "spots" });
  const chosen = svg("g", { class: "chosen" });
  const square = { viewBox: "0 0 1000 1000", preserveAspectRatio: "none" };
  const marker = svg("svg", { ...square, class: "marker" });
  const overlay = svg("svg", square, dims, spots, chosen);
  const paper = h("div", { class: "page" }, picture, marker, overlay);
  const tools = h("div", { class: "tools", role: "group", "aria-label": "Selected part", hidden: true });
  const toast = h("div", { class: "toast", role: "status", hidden: true });
  const stage = h("div", { class: "stage" }, paper, tools, toast);
  let activeTab = "lecture"; // lecture | tutor | quiz
  let tutorMessages = [];
  let tutorLoadedPage = -1;
  let tutorBusy = false;
  let quizData = null; // { status, title, questions, engine }
  let quizLoadedKey = "";
  let quizBusy = false;
  let quizAnswers = {}; // index -> chosen option index
  let quizSubmitted = false;

  const lecturePane = h("div", { class: "board-body", role: "tabpanel", "aria-label": "Lecture" });
  const tutorPane = h("div", { class: "board-body", role: "tabpanel", "aria-label": "Ask Tutor", hidden: true });
  const quizPane = h("div", { class: "board-body", role: "tabpanel", "aria-label": "Quiz", hidden: true });
  const tabButtons = [
    ["lecture", "Lecture"],
    ["tutor", "Ask Tutor"],
    ["quiz", "Quiz"],
  ].map(([idKey, label]) =>
    h("button", { type: "button", role: "tab", "aria-selected": String(idKey === activeTab), onclick: () => setTab(idKey) }, label));
  const boardTabs = h("div", { class: "board-tabs", role: "tablist", "aria-label": "Tutor panel" }, tabButtons);
  const board = h("aside", { class: "board", "aria-label": "Lecture" }, boardTabs, lecturePane, tutorPane, quizPane);
  const steps = h("div", { class: "steps", role: "group", "aria-label": "Steps on this page" });

  // Lecture length and where the student is in it.
  let lectureProgress = doc.progress && doc.progress.mode === mode ? doc.progress : null;
  const meterFill = h("span");
  const meterTime = h("strong", { class: "meter-time" });
  const meterWhere = h("span", { class: "meter-where" });
  const meterLeft = h("span", { class: "meter-left" });
  const meter = h("button", { class: "meter", type: "button", hidden: true, "aria-label": "Lecture length and position. Open the lecture map",
    onclick: () => showMap() },
    meterTime, meterWhere, h("i", { class: "meter-bar" }, meterFill), meterLeft);

  function setTab(nextTab) {
    activeTab = nextTab;
    tabButtons.forEach((b, idx) => b.setAttribute("aria-selected", String(["lecture", "tutor", "quiz"][idx] === activeTab)));
    lecturePane.hidden = activeTab !== "lecture";
    tutorPane.hidden = activeTab !== "tutor";
    quizPane.hidden = activeTab !== "quiz";
    if (activeTab === "tutor") loadTutor(page);
    if (activeTab === "quiz") loadQuiz(page);
  }

  const pageInput = h("input", { type: "number", min: String(doc.first), max: String(doc.last), "aria-label": "Page",
    onchange: () => {
      const wanted = Math.min(doc.last, Math.max(doc.first, Math.round(Number(pageInput.value)) || page));
      pageInput.value = wanted;
      if (wanted !== page) open(wanted);
      pageInput.blur();
    } });
  const modes = ["quick", "full"].map((value) => h("button", { type: "button", onclick: () => setMode(value) }, value === "quick" ? "Quick" : "Full"));
  const teacher = h("select", { "aria-label": "Teacher", title: "Who explains the pages that are not ready yet",
    onchange: () => { useEngine(teacher.value); teacher.blur(); } },
    engines.filter((e) => e.installed).map((e) => h("option", { value: e.id }, e.label)));
  const voiceSelect = h("select", { "aria-label": "Voice", title: "Lecture voice for pages not yet recorded",
    onchange: () => { useVoice(voiceSelect.value); voiceSelect.blur(); } },
    voices.map((v) => h("option", { value: v.id, selected: v.id === (doc.voice || "heart") }, v.label)));

  const button = (name, label, action) => h("button", { class: "icon", type: "button", title: label, "aria-label": label, onclick: action }, icon(name));
  const backButton = button("back", "Previous step (Left arrow)", () => move(-1));
  const playButton = button("play", "Play (Space)", toggle);
  playButton.classList.add("play");
  const nextButton = button("next", "Next step (Right arrow)", () => move(1));
  const repeatButton = button("repeat", "Repeat this step (R)", repeat);
  const zoomButton = button("zoom", "Zoom (Z)", zoom);
  const muteButton = button("sound", "Mute (M)", mute);
  const speeds = h("select", { "aria-label": "Speed", onchange: () => { setSpeed(Number(speeds.value)); speeds.blur(); } },
    SPEEDS.map((s) => h("option", { value: String(s) }, `${s}×`)));
  const fullButton = button("expand", "Full screen (F)", fullscreen);
  const boardButton = button("board", "Hide the side panel (T)", toggleTheater);
  const notesLink = h("a", { class: "button plain", href: `/api/docs/${id}/transcript?mode=${mode}`, download: `${doc.name} notes` }, "Notes");
  const volumeInput = h("input", { type: "range", min: "0", max: "100", step: "1", value: String(Math.round(volume * 100)),
    "aria-label": "Volume", title: "Volume",
    oninput: () => { volume = Number(volumeInput.value) / 100; audio.volume = muted ? 0 : volume; saved.set("volume", String(volume)); } });

  const check = (label, get, set) => h("label", { class: "check" },
    h("input", { type: "checkbox", checked: get(), onchange: (event) => set(event.target.checked) }), label);
  const loopCheck = check("Repeat this step", () => loopStep, (v) => { loopStep = v; saved.set("loop", v ? "yes" : "no"); });
  const pauseCheck = check("Pause at the end of each page", () => pausePage, (v) => { pausePage = v; saved.set("pausePage", v ? "yes" : "no"); });
  const capOut = h("span", {}, `${Math.round(capScale * 100)}%`);
  const dimInput = h("input", { type: "range", min: "30", max: "90", step: "1", value: String(Math.round(dim * 100)), "aria-label": "Spotlight strength",
    oninput: () => { dim = Number(dimInput.value) / 100; saved.set("dim", String(dim)); applyView(); } });
  const settings = h("details", { class: "view-settings" },
    h("summary", { class: "button plain", title: "Playback and view options", "aria-label": "Playback and view options" }, "Options"),
    h("div", { class: "view-panel" },
      h("div", { class: "view-row" }, h("span", {}, "Volume"), volumeInput),
      h("div", { class: "view-row" }, h("span", {}, "Spotlight"), dimInput),
      h("div", { class: "view-row" }, h("span", {}, "Caption size"), capOut,
        h("button", { class: "button plain", type: "button", "aria-label": "Smaller captions", onclick: () => setCap(capScale - 0.1) }, "A−"),
        h("button", { class: "button plain", type: "button", "aria-label": "Larger captions", onclick: () => setCap(capScale + 0.1) }, "A+")),
      loopCheck, pauseCheck,
      h("div", { class: "view-row" },
        h("button", { class: "button plain", type: "button", onclick: () => toggleTheater() }, "Side panel (T)"),
        h("button", { class: "button plain", type: "button", onclick: () => showHelp() }, "? Keys"))));

  const shell = h("div", { class: "player" },
    h("header", { class: "bar" },
      h("a", { class: "button plain", href: "#/" }, "All documents"),
      h("span", { class: "title", title: doc.name }, doc.name),
      h("div", { class: "pager" }, button("back", "Previous page (Shift + Left arrow)", () => turn(-1)), pageInput,
        h("span", {}, `of ${doc.last}`), button("next", "Next page (Shift + Right arrow)", () => turn(1))),
      h("div", { class: "switch", role: "group", "aria-label": "Pace" }, modes), teacher, voiceSelect, notesLink, settings),
    stage, board,
    h("footer", { class: "controls" }, h("div", {}, backButton, playButton, nextButton, repeatButton), steps,
      h("div", {}, zoomButton, boardButton, fullButton, muteButton, speeds), meter));
  root.replaceChildren(shell);
  applyView();

  function applyView() {
    shell.style.setProperty("--cap", String(capScale));
    shell.style.setProperty("--dim", String(dim));
    shell.classList.toggle("theater", theater);
    capOut.textContent = `${Math.round(capScale * 100)}%`;
    loopCheck.querySelector("input").checked = loopStep;
    pauseCheck.querySelector("input").checked = pausePage;
    boardButton.setAttribute("aria-pressed", String(theater));
  }

  function setCap(value) {
    capScale = Math.min(1.4, Math.max(0.85, Math.round(value * 20) / 20));
    saved.set("capScale", String(capScale));
    applyView();
  }

  function toggleTheater() {
    theater = !theater;
    saved.set("theater", theater ? "yes" : "no");
    applyView();
    requestAnimationFrame(fit);
  }

  function fullscreen() {
    const done = document.fullscreenElement ? document.exitFullscreen?.() : shell.requestFullscreen?.();
    Promise.resolve(done).catch(() => {});
  }

  function showHelp() {
    const rows = [
      ["Space", "Play or pause"], ["← →", "Previous or next step"], ["Shift + ← →", "Previous or next page"],
      ["R", "Repeat step"], ["H", "Highlight step"], ["C", "Clip step as a card"], ["Z", "Zoom and follow"],
      ["M", "Mute"], ["[ ]", "Slower or faster"], ["0", "Normal speed"], ["L", "Repeat this step"],
      ["T", "Hide or show the side panel"], ["F", "Full screen"], ["+ −", "Caption size"],
      ["Esc", "Close a selection"], ["?", "This list"],
    ];
    ask((close) => [
      h("div", { class: "help" }, h("h2", {}, "Keys in a lecture"),
        h("dl", {}, rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])),
        h("p", {}, "Drag over the page to highlight or clip any part of it. Click a highlighted part to jump to its step."),
        h("div", { class: "row" }, h("button", { class: "button main", type: "button", onclick: () => close(null) }, "Close"))),
    ], "help").catch(() => {});
  }

  /** Place the page: all of it, or large enough to read and moved to where the lecture is. */
  function fit() {
    const gap = 14;
    const ratio = picture.naturalWidth / picture.naturalHeight || 1.414;
    const room = { w: stage.clientWidth, h: stage.clientHeight };
    const whole = Math.max(0, Math.min(room.w - gap * 2, (room.h - gap * 2) * ratio));
    const width = zoomed() ? Math.max(whole, ratio < 1 ? Math.min(room.w - gap * 2, 1100) : whole * 1.7) : whole;
    const size = { w: width, h: width / ratio };
    const boxes = (!ended && now()?.boxes) || [];
    const edge = (n, pick, other) => (boxes.length ? pick(...boxes.map((b) => b[n])) : other);
    const spot = { x0: edge(0, Math.min, 0), y0: edge(1, Math.min, 0), x1: edge(2, Math.max, 1), y1: edge(3, Math.max, 0) };
    const place = (space, length, from, to) => {
      if (length <= space - gap * 2) return (space - length) / 2;
      const fits = (to - from) * length < space - 80;
      const start = fits ? space / 2 - ((from + to) / 2) * length : 40 - from * length;
      return start;
    };
    const keep = (value, space, length) => (length <= space - gap * 2 ? value : Math.min(gap, Math.max(space - gap - length, value)));
    const left = place(room.w, size.w, spot.x0, spot.x1), top = place(room.h, size.h, spot.y0, spot.y1);
    const at = { x: keep(keep(left, room.w, size.w) + pan.x, room.w, size.w), y: keep(keep(top, room.h, size.h) + pan.y, room.h, size.h) };
    pan = { x: at.x - keep(left, room.w, size.w), y: at.y - keep(top, room.h, size.h) };
    Object.assign(paper.style, { width: `${size.w}px`, height: `${size.h}px`, left: `${at.x}px`, top: `${at.y}px` });
  }

  const shape = () => (picture.naturalWidth < picture.naturalHeight ? "tall" : "wide");
  const zoomed = () => saved.get(`zoom.${shape()}`, shape() === "tall" ? "yes" : "no") === "yes";

  function zoom() {
    saved.set(`zoom.${shape()}`, zoomed() ? "no" : "yes");
    pan = { x: 0, y: 0 };
    fit();
    drawButtons();
  }

  stage.addEventListener("wheel", (event) => {
    if (!zoomed() || event.ctrlKey) return;
    event.preventDefault();
    pan = { x: pan.x - event.deltaX, y: pan.y - event.deltaY };
    unselect();
    paper.classList.add("held"); // follow the hand at once, without gliding
    fit();
    paper.getBoundingClientRect();
    paper.classList.remove("held");
  }, { passive: false });

  const resizer = new ResizeObserver(fit);
  resizer.observe(stage);
  picture.addEventListener("load", () => { fit(); drawButtons(); });

  // ----------------------------------------------------------------- pages
  const now = () => data.steps?.[step];

  function open(wanted, at = 0, going = 1) {
    silence();
    visit++;
    page = wanted;
    step = at;
    way = going;
    ended = false;
    data = { status: "waiting" };
    marks = { highlights: [], cards: [] };
    tutorMessages = [];
    tutorLoadedPage = -1;
    quizData = null;
    quizLoadedKey = "";
    quizAnswers = {};
    quizSubmitted = false;
    unselect();
    loadMarks();
    if (activeTab === "tutor") loadTutor(page);
    if (activeTab === "quiz") loadQuiz(page);
    picture.src = `/api/docs/${id}/pages/${page}.png`;
    picture.alt = `Page ${page}`;
    draw();
    poll();
  }

  async function poll() {
    clearTimeout(pollTimer);
    const mine = visit;
    let fresh;
    try {
      fresh = await api(`/docs/${id}/watch`, { method: "POST", body: { page, step, mode } });
    } catch (error) {
      if (mine !== visit) return;
      if (data.status !== "ready") { data = { status: "lost", message: error.message }; draw(); }
      pollTimer = setTimeout(poll, 4000);
      return;
    }
    if (mine !== visit) return;
    const first = data.status !== "ready" && fresh.status === "ready";
    data = fresh;
    if (fresh.progress) { lectureProgress = fresh.progress; drawMeter(); }
    if (data.status === "skipped") {
      if (way < 0 && page > doc.first) open(page - 1, 0, -1);
      else if (page < doc.last) open(page + 1);
      else finish();
      return;
    }
    if (data.status === "ready") {
      step = Math.min(step, data.steps.length - 1);
      if (aim) {
        const shared = data.steps.map((s) => s.boxes.filter((b) => aim.some((a) => meet(a, b))).length);
        if (Math.max(...shared) > 0) step = shared.indexOf(Math.max(...shared));
        aim = null;
      }
      if (first) {
        draw();
        start();
        if (page < doc.last) new Image().src = `/api/docs/${id}/pages/${page + 1}.png`;
      } else {
        drawSteps();
        drawNotice();
        if (playing && !sounding() && !stepTimer && !ended) start();
      }
      const done = data.voice_trouble || data.steps.every((s) => s.audio);
      if (!done) pollTimer = setTimeout(poll, 1500);
    } else {
      drawState();
      pollTimer = setTimeout(poll, 1500);
    }
  }

  function turn(by) {
    const wanted = page + by;
    if (wanted < doc.first) return;
    if (wanted > doc.last) finish();
    else open(wanted, 0, by);
  }

  function finish() {
    silence();
    ended = true;
    playing = false;
    draw();
  }

  function setMode(value) {
    if (value === mode) return;
    mode = value;
    lectureProgress = null; // the other pace has its own length
    open(page);
  }

  async function useVoice(value) {
    try {
      const savedDoc = await api(`/docs/${id}`, { method: "PATCH", body: { voice: value } });
      doc.voice = savedDoc?.voice ?? value;
    } catch (error) {
      data = { status: "lost", message: error.message };
    }
    draw();
    poll();
  }

  async function useEngine(value) {
    try {
      const savedDoc = await api(`/docs/${id}`, { method: "PATCH", body: { engine: value } });
      engine = value;
      doc.model = savedDoc?.model ?? doc.model;
    } catch (error) {
      data = { status: "lost", message: error.message };
    }
    draw();
    poll();
  }

  // --------------------------------------------------- highlights and cards
  let marks = { highlights: [], cards: [] };
  let selection = null; // { area, boxes, text } while the tools are open
  let toastTimer = 0;
  const meet = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];

  async function loadMarks() {
    const mine = visit;
    try {
      const fresh = await api(`/docs/${id}/pages/${page}/marks`);
      if (mine === visit) { marks = fresh; drawMarks(); }
    } catch { /* the lecture itself reports a lost connection */ }
  }

  function drawMarks() {
    marker.replaceChildren(
      ...marks.highlights.flatMap((m) => m.boxes.map((b) => boxRect(b, { class: "highlight" }, 3))),
      ...marks.cards.flatMap((c) => c.boxes.map((b) =>
        svg("rect", { class: "clipped", x: b[0] * 1000 - 10, y: b[1] * 1000 - 5, width: 4, height: (b[3] - b[1]) * 1000 + 10 }))));
    drawKeep();
  }

  const stepHighlight = () => marks.highlights.find((m) => samePlace(m.boxes, now()?.boxes));
  const stepCard = () => marks.cards.find((c) => !c.picture && samePlace(c.boxes, now()?.boxes));

  function drawKeep() {
    const place = lecturePane.querySelector(".keep");
    if (!place) return;
    place.replaceChildren(
      h("button", { class: "button", type: "button", title: "H", "aria-pressed": String(Boolean(stepHighlight())), onclick: highlightStep }, stepHighlight() ? "Highlighted" : "Highlight"),
      h("button", { class: "button", type: "button", title: "C", "aria-pressed": String(Boolean(stepCard())), onclick: clipStep }, stepCard() ? "Clipped" : "Clip for revision"),
      data.status === "ready" && data.steps.length > 1 && h("button", { class: "button plain", type: "button", title: "Save every step's flashcard on this page at once", onclick: saveAllPageCards }, "Save all cards"));
  }

  async function saveAllPageCards() {
    try {
      const res = await api(`/docs/${id}/pages/${page}/cards/from-lecture`, { method: "POST", body: { mode } });
      await loadMarks();
      if (res.added > 0) say(`Saved ${res.added} ${res.added === 1 ? "card" : "cards"}${res.skipped ? ` (${res.skipped} already kept)` : ""}.`);
      else say("All cards from this page are already saved.");
    } catch (error) {
      say(error.message);
    }
  }

  function say(text, ...actions) {
    clearTimeout(toastTimer);
    toast.replaceChildren(text, ...actions.map(([label, action]) => h("button", { class: "button plain", type: "button", onclick: () => { toast.hidden = true; action(); } }, label)));
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, 6000);
  }

  /** Do something to the marks of this page, then show them. One at a time, so a double press is not two cards. */
  let saving = false;
  async function keep(work) {
    if (saving) return undefined;
    saving = true;
    try {
      return await work();
    } catch (error) {
      say(error.message);
      return undefined;
    } finally {
      saving = false;
      await loadMarks();
    }
  }

  const addHighlight = (boxes, text) => api(`/docs/${id}/pages/${page}/highlights`, { method: "POST", body: { boxes, text } });
  const addCard = (body) => api(`/docs/${id}/pages/${page}/cards`, { method: "POST", body });
  const drop = (kind, item) => keep(() => api(`/${kind}/${item.id}`, { method: "DELETE" }));

  function highlightStep() {
    const current = now();
    if (!current || ended) return;
    const old = stepHighlight();
    if (old) drop("highlights", old);
    else keep(() => addHighlight(current.boxes, current.text));
  }

  async function clipStep() {
    const current = now();
    if (!current || ended) return;
    const old = stepCard();
    if (old) return change(old);
    const card = await keep(() => addCard({ boxes: current.boxes, q: current.card.q, a: current.card.a, tag: current.exam_tag }));
    if (card) say(`Clipped: ${card.q}`, ["Change", () => change(card)], ["Undo", () => drop("cards", card)]);
  }

  /** Stop the voice while a dialog is open, and go on after it. */
  async function paused(work) {
    const was = playing && !ended;
    if (was) toggle();
    try { return await work(); } finally { if (was && !playing && stillHere()) toggle(); }
  }

  const change = (card) => paused(() => keep(() => changeCard(card)));

  async function clipArea() {
    const { area, boxes, text } = selection;
    unselect();
    const [, term, rest] = text.match(/^\W*([^:]{3,70}):\s+(.+)$/s) ?? [];
    const size = [area[2] - area[0], area[3] - area[1]];
    const preview = h("div", { class: "crop", role: "img", "aria-label": "The part to keep" });
    const ratio = (size[0] * picture.naturalWidth) / (size[1] * picture.naturalHeight);
    const at = (n) => (size[n] < 1 ? (area[n] / (1 - size[n])) * 100 : 0);
    Object.assign(preview.style, { backgroundImage: `url("${picture.src}")`, aspectRatio: String(ratio), maxWidth: `calc(240px * ${ratio})`,
      backgroundSize: `${100 / size[0]}% ${100 / size[1]}%`, backgroundPosition: `${at(0)}% ${at(1)}%` });
    const step = data.steps?.find((s) => s.boxes.some((b) => boxes.some((a) => samePlace(a, b))));
    await paused(async () => {
      const written = await writeCard({ title: "Clip for revision", q: term ? `${term}: what do you remember?` : "", a: rest ?? text, picture: preview });
      if (written && await keep(() => addCard({ boxes, ...written, tag: step?.exam_tag ?? "none", picture: area }))) say("Clipped for revision.");
    });
  }

  function unselect() {
    selection = null;
    tools.hidden = true;
    chosen.replaceChildren();
    stage.classList.remove("choosing"); // the page is dark again
  }

  async function select(area) {
    const mine = visit;
    let found;
    try {
      found = await api(`/docs/${id}/pages/${page}/select`, { method: "POST", body: { area } });
    } catch (error) {
      unselect();
      return say(error.message);
    }
    if (mine !== visit) return;
    selection = { area, ...found };
    chosen.replaceChildren(...found.boxes.map((b) => boxRect(b, { class: "picked" }, 3)));
    const under = marks.highlights.filter((m) => m.boxes.some((b) => found.boxes.some((a) => meet(a, b))));
    const tool = (label, action) => h("button", { class: "button plain", type: "button", onclick: action }, label);
    tools.replaceChildren(
      under.length ? tool("Remove highlight", () => { unselect(); keep(() => Promise.all(under.map((m) => api(`/highlights/${m.id}`, { method: "DELETE" })))); })
        : tool("Highlight", () => { const { boxes, text } = selection; unselect(); keep(() => addHighlight(boxes, text)); }),
      tool("Clip for revision", clipArea), tool("Cancel", unselect));
    tools.hidden = false;
    const sheet = paper.getBoundingClientRect(), room = stage.getBoundingClientRect();
    const left = sheet.left - room.left + area[0] * sheet.width, below = sheet.top - room.top + area[3] * sheet.height + 8;
    tools.style.left = `${Math.max(8, Math.min(left, room.width - tools.offsetWidth - 8))}px`;
    tools.style.top = `${Math.max(8, Math.min(below, room.height - tools.offsetHeight - 8))}px`;
  }

  let pull = null; // { x, y } where a drag began, as fractions of the page
  let pulled = false;
  const spotOf = (event) => {
    const sheet = paper.getBoundingClientRect();
    const share = (value) => Math.min(1, Math.max(0, value));
    return { x: share((event.clientX - sheet.left) / sheet.width), y: share((event.clientY - sheet.top) / sheet.height) };
  };
  const areaTo = (event) => {
    const end = spotOf(event);
    return [Math.min(pull.x, end.x), Math.min(pull.y, end.y), Math.max(pull.x, end.x), Math.max(pull.y, end.y)];
  };
  paper.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    pulled = false;
    pull = { ...spotOf(event), px: event.clientX, py: event.clientY };
  });
  paper.addEventListener("pointermove", (event) => {
    if (!pull || (!pulled && Math.hypot(event.clientX - pull.px, event.clientY - pull.py) < 6)) return;
    if (!pulled) { pulled = true; unselect(); stage.classList.add("choosing"); paper.setPointerCapture(event.pointerId); }
    chosen.replaceChildren(boxRect(areaTo(event), { class: "pull" }, 0));
  });
  paper.addEventListener("pointerup", (event) => {
    if (pull && pulled) {
      const area = areaTo(event);
      if (area[2] - area[0] > 0.005 && area[3] - area[1] > 0.005) select(area);
      else unselect();
    }
    pull = null;
  });
  paper.addEventListener("pointercancel", () => { pull = null; unselect(); });
  // A drag ends in a click, which must not jump to another step.
  paper.addEventListener("click", (event) => {
    if (pulled) event.stopPropagation();
    else if (selection) { event.stopPropagation(); unselect(); }
    pulled = false;
  }, true);

  // ---------------------------------------------------------------- playing
  const sounding = () => !audio.paused || clock !== 0;

  function silence() {
    audio.pause();
    clearInterval(clock);
    clearTimeout(stepTimer);
    clock = stepTimer = clockAt = 0;
    loaded = "";
  }

  /** Begin or go on with the current step, if it is ready and the student wants to listen. */
  function start() {
    const current = now();
    if (!current || ended) return drawButtons();
    if (current.audio) {
      if (loaded !== current.audio) {
        loaded = current.audio;
        audio.src = current.audio;
      }
      audio.defaultPlaybackRate = audio.playbackRate = speed;
      audio.volume = volume;
      audio.muted = muted;
      if (playing) {
        audio.play().catch((error) => {
          // The browser wants a click before the first sound. A changed recording is not a problem.
          if (error.name === "NotAllowedError") { playing = false; drawButtons(); }
        });
      }
    } else if (data.voice_trouble && playing && !clock) {
      const length = current.narration.split(/\s+/).length / 2.5;
      clock = setInterval(() => {
        clockAt += (0.1 * speed) / length;
        progress(clockAt);
        if (clockAt >= 1) { clearInterval(clock); clock = 0; stepOver(); }
      }, 100);
    }
    drawButtons();
  }

  function stepOver() {
    progress(1);
    if (loopStep && !ended) {
      stepTimer = setTimeout(() => { stepTimer = 0; go(step); }, PAUSE / speed);
      return;
    }
    if (pausePage && data.status === "ready" && step >= data.steps.length - 1 && page < doc.last) {
      playing = false;
      drawButtons();
      say("End of page. Press play or → to go on.", ["Next page", () => { playing = true; turn(1); }]);
      return;
    }
    stepTimer = setTimeout(() => { stepTimer = 0; move(1); }, PAUSE / speed);
  }
  audio.addEventListener("ended", stepOver);
  audio.addEventListener("timeupdate", () => { if (audio.duration && loaded) progress(audio.currentTime / audio.duration); });

  function go(wanted) {
    silence();
    unselect();
    ended = false;
    step = wanted;
    draw();
    start();
    poll(); // remembers the place, and records this step first
  }

  function move(by) {
    if (ended) { if (by < 0) { ended = false; open(page); } return; }
    if (data.status !== "ready") return turn(by);
    const wanted = step + by;
    if (wanted < 0) return page > doc.first ? turn(-1) : go(0);
    if (wanted >= data.steps.length) return turn(1);
    go(wanted);
  }

  function toggle() {
    if (ended) { playing = true; return open(doc.first); }
    playing = !playing;
    if (playing) {
      if (!stepTimer) start();
    } else {
      audio.pause();
      clearInterval(clock);
      clock = 0;
      if (stepTimer) { clearTimeout(stepTimer); stepTimer = 0; }
    }
    drawButtons();
  }

  function repeat() {
    if (!now()) return;
    playing = true;
    go(step);
  }

  function mute() {
    muted = !muted;
    audio.muted = muted;
    saved.set("muted", muted ? "yes" : "no");
    drawButtons();
  }

  function setSpeed(value) {
    speed = SPEEDS.includes(value) ? value : 1;
    audio.defaultPlaybackRate = audio.playbackRate = speed;
    saved.set("speed", speed);
    drawButtons();
    drawMeter(audio.duration && loaded ? audio.currentTime / audio.duration : 0);
  }

  function stepSpeed(by) {
    const at = Math.max(0, Math.min(SPEEDS.length - 1, SPEEDS.indexOf(speed) + by));
    setSpeed(SPEEDS[at]);
  }

  // ---------------------------------------------------------------- drawing
  function drawSpotlight() {
    for (const old of dims.children) {
      old.lastChild.style.opacity = 0;
      setTimeout(() => old.remove(), 380);
    }
    spots.replaceChildren();
    if (data.status !== "ready" || ended) return;
    const light = spotlight(now().boxes);
    light.lastChild.style.opacity = 0;
    dims.append(light);
    light.getBoundingClientRect(); // lets the fade begin from here
    light.lastChild.style.opacity = 1;
    data.steps.forEach((s, n) => {
      const group = svg("g", { class: n === step ? "now" : "" }, svg("title"), ...s.boxes.map((b) => boxRect(b, { class: "spot" })));
      group.firstChild.textContent = s.heading;
      group.addEventListener("click", () => { if (n !== step) go(n); });
      spots.append(group);
    });
  }

  let sentences = [];

  function drawBoard() {
    const current = now();
    let from = 0;
    sentences = (current.narration.match(/.+?(?:[.!?]+["”’)]*(?=\s+[A-Z₹“"'])|$)/gs) ?? [current.narration]).map((text) => {
      const part = { el: h("span", {}, text), from };
      from += text.length;
      return part;
    });
    sentences.forEach((s) => { s.from /= from || 1; });
    lecturePane.replaceChildren(...[
      h("div", { class: "where" }, h("span", {}, `${step + 1} of ${data.steps.length}`),
        h("span", { class: "pct" }, ""), TAGS[current.exam_tag] && h("span", { class: `tag ${current.exam_tag}` }, TAGS[current.exam_tag])),
      h("h1", {}, current.heading),
      h("p", { class: "caption" }, sentences.map((s) => s.el)),
      data.steps.length > 1 && h("nav", { class: "outline", "aria-label": "Steps on this page" },
        data.steps.map((s, n) => h("button", { type: "button", class: n === step ? "now" : "",
          "aria-current": n === step ? "step" : undefined, onclick: () => go(n) }, `${n + 1}. ${s.heading}`))),
      h("p", { class: "hint notice", role: "status" }),
      h("div", { class: "keep" }),
      current.key_facts.length > 0 && h("section", { class: "notes" }, h("h2", {}, "Worth remembering"),
        h("ul", {}, current.key_facts.map((f) => h("li", {}, f))),
        current.doubtful.length > 0 && h("p", { class: "doubt" }, `Check on the page: ${current.doubtful.join(", ")} is not in the highlighted lines.`)),
      current.background && h("section", { class: "notes outside" }, h("h2", {}, "Not in the PDF"), h("p", {}, current.background)),
    ].filter(Boolean));
    lecturePane.scrollTop = 0;
    progress(0);
    drawNotice();
    drawKeep();
  }

  function drawNotice() {
    const notice = lecturePane.querySelector(".notice");
    if (!notice) return;
    notice.textContent = now()?.audio ? "" : data.voice_trouble
      ? `No voice: ${data.voice_trouble}` : "Recording this step…";
    notice.hidden = !notice.textContent;
  }

  function progress(share) {
    sentences.forEach((s, n) => {
      const until = sentences[n + 1]?.from ?? 1.01;
      s.el.className = share >= until ? "said" : share >= s.from ? "now" : "";
    });
    const fill = steps.children[step]?.querySelector("b");
    if (fill) fill.style.width = `${Math.min(1, share) * 100}%`;
    const pct = lecturePane.querySelector(".pct");
    if (pct) pct.textContent = share > 0 && share < 1 ? `${Math.round(share * 100)}%` : "";
    drawMeter(share);
  }

  // ------------------------------------------------------- Lecture length and position
  /** Seconds of the whole lecture before the current step, from the server's last count. */
  function pageStartSeconds() {
    const p = lectureProgress;
    if (!p || data.status !== "ready" || p.current_page !== page) return null;
    const before = data.steps.slice(0, Math.min(p.current_step, data.steps.length)).reduce((a, s) => a + (s.duration || 0), 0);
    return Math.max(0, p.elapsed_seconds - before);
  }

  function drawMeter(share = 0) {
    const p = lectureProgress;
    if (!p) { meter.hidden = true; return; }
    meter.hidden = false;
    const total = p.estimated_total_seconds;
    let elapsed = p.elapsed_seconds;
    const start = pageStartSeconds();
    if (start !== null && !ended) {
      const done = data.steps.slice(0, step).reduce((a, s) => a + (s.duration || 0), 0);
      elapsed = start + done + Math.min(1, Math.max(0, share)) * (data.steps[step]?.duration || 0);
    } else if (ended) {
      elapsed = total;
    }
    elapsed = Math.min(elapsed, total || elapsed);
    const left = Math.max(0, total - elapsed);
    const pct = total > 0 ? Math.min(100, (elapsed / total) * 100) : 0;
    const approx = p.exact ? "" : "~";
    const pageOf = `Page ${page - doc.first + 1} of ${p.total_pages}`;
    const stepOf = data.status === "ready" && data.steps?.length ? ` · Step ${step + 1} of ${data.steps.length}` : "";
    meterFill.style.width = `${pct}%`;
    meterTime.textContent = total > 0 ? `${clock(elapsed)} / ${approx}${clock(total)}` : "Length not known yet";
    meterWhere.textContent = `${pageOf}${stepOf}`;
    meterLeft.textContent = total > 0
      ? `${Math.round(pct)}% · ${approx}${spoken(left / speed)} left${speed !== 1 ? ` at ${speed}×` : ""}`
      : "";
    meter.title = p.complete
      ? `Whole lecture: ${approx}${spoken(total)} at normal speed (${p.prepared_pages} pages${p.skipped_pages ? `, ${p.skipped_pages} skipped` : ""}). Click for the page-by-page map.`
      : `${p.prepared_pages} of ${p.total_pages} pages prepared (${spoken(p.prepared_seconds)}). The total is estimated from them until every page is ready. Click for the map.`;
  }

  async function showMap() {
    let info;
    try { info = await api(`/docs/${id}/progress?mode=${mode}`); } catch (error) { return say(error.message); }
    const approx = info.exact ? "" : "~";
    const rows = info.pages.map((pg) => {
      const here = pg.page === page;
      const passed = pg.page < page;
      const label = pg.status === "ready" ? `${pg.exact ? "" : "~"}${clock(pg.seconds)}`
        : pg.status === "skipped" ? "skipped" : "not ready";
      return h("li", { class: `${here ? "here" : ""} ${passed ? "passed" : ""} ${pg.status}` },
        h("button", { type: "button", disabled: pg.status === "skipped", onclick: () => { close(); if (pg.page !== page) open(pg.page); } },
          h("span", { class: "map-page" }, `p.${pg.page}`),
          h("span", { class: "map-title" }, pg.title || (pg.status === "unprepared" ? "Not prepared yet" : "")),
          h("span", { class: "map-steps" }, pg.steps ? `${pg.steps} steps` : ""),
          h("span", { class: "map-time" }, label)));
    });
    let close = () => {};
    paused(() => ask((done) => {
      close = () => done(null);
      return [h("div", { class: "lecture-map" },
        h("header", {}, h("h2", {}, "Lecture map"), h("button", { class: "button plain", type: "button", onclick: () => done(null) }, "Close")),
        h("div", { class: "map-summary" },
          h("div", { class: "stat-card gold" }, h("strong", {}, `${approx}${spoken(info.estimated_total_seconds)}`), h("span", {}, "Total length")),
          h("div", { class: "stat-card teal" }, h("strong", {}, spoken(info.elapsed_seconds)), h("span", {}, "Behind you")),
          h("div", { class: "stat-card" }, h("strong", {}, `${approx}${spoken(info.remaining_seconds)}`), h("span", {}, "Ahead")),
          h("div", { class: "stat-card" }, h("strong", {}, `${info.pct}%`), h("span", {}, "Done"))),
        h("p", { class: "hint" }, info.complete
          ? `All ${info.total_pages} pages are prepared (${info.mode} pace). Times are at normal speed${info.exact ? ", measured from the recordings" : "; pages without a recording yet are estimated from their words"}.`
          : `${info.prepared_pages} of ${info.total_pages} pages are prepared (${info.mode} pace). The total is estimated from them; build the whole lecture from the library for an exact figure.`),
        h("ol", { class: "map-list" }, rows))];
    }, "map-dialog"));
  }

  // ------------------------------------------------------- Ask Tutor & Quiz
  async function loadTutor(targetPage) {
    if (tutorLoadedPage === targetPage) { drawTutor(); return; }
    const mine = visit;
    try {
      const res = await api(`/docs/${id}/pages/${targetPage}/tutor`);
      if (mine !== visit) return;
      tutorMessages = res.messages || [];
      tutorLoadedPage = targetPage;
      drawTutor();
    } catch (error) {
      if (mine === visit) drawTutor(error.message);
    }
  }

  async function sendTutorQuestion(text) {
    const question = text.trim();
    if (!question || tutorBusy) return;
    tutorBusy = true;
    drawTutor("", question);
    try {
      const res = await api(`/docs/${id}/pages/${page}/tutor`, { method: "POST", body: { question, step: data.status === "ready" ? step : null } });
      tutorMessages = res.messages || [];
      tutorLoadedPage = page;
      drawTutor();
    } catch (error) {
      drawTutor(error.message);
    } finally {
      tutorBusy = false;
    }
  }

  function makeCardFromTutor(answerText, questionText = "") {
    const boxes = (!ended && now()?.boxes?.length ? now().boxes : [[0.05, 0.05, 0.95, 0.15]]);
    paused(() => keep(() => writeCard({
      title: "Save tutor answer as card",
      q: questionText || "Key takeaway from this page?",
      a: answerText,
    }).then((written) => written && addCard({ boxes, ...written, tag: now()?.exam_tag ?? "none" }))));
  }

  function drawTutor(errMsg = "", pendingQ = "") {
    const chatList = h("div", { class: "chat-list" },
      tutorMessages.length === 0 && !pendingQ && h("p", { class: "hint" }, "Ask anything about page " + page + ". Uses your free teacher model and saves the Q&A here."),
      tutorMessages.map((m, idx) => {
        const prevUser = m.role === "assistant" && idx > 0 && tutorMessages[idx - 1].role === "user" ? tutorMessages[idx - 1].content : "";
        return h("div", { class: `msg ${m.role}` }, m.content,
          m.role === "assistant" && h("div", { class: "msg-actions" },
            h("button", { class: "button plain", type: "button", onclick: () => makeCardFromTutor(m.content, prevUser) }, "+ Save as card")));
      }),
      pendingQ && h("div", { class: "msg user" }, pendingQ),
      tutorBusy && h("div", { class: "msg assistant" }, "Thinking…"));

    const input = h("textarea", { placeholder: "Ask a doubt about this page…", rows: "2", disabled: tutorBusy,
      onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendTutorQuestion(input.value); } } });
    const chips = [
      "Explain this simpler",
      "Give a concrete example",
      "Any Prelims trap here?",
      "How to use this in Mains?",
    ].map((prompt) => h("button", { class: "chip", type: "button", disabled: tutorBusy, onclick: () => sendTutorQuestion(prompt) }, prompt));

    tutorPane.replaceChildren(h("div", { class: "tutor-pane" },
      h("div", { class: "tutor-head" },
        h("h2", {}, "Ask the Tutor"),
        tutorMessages.length > 0 && h("button", { class: "button plain", type: "button", onclick: async () => {
          await api(`/docs/${id}/pages/${page}/tutor`, { method: "DELETE" });
          tutorMessages = [];
          drawTutor();
        } }, "Clear")),
      h("div", { class: "chips" }, chips),
      chatList,
      errMsg && h("p", { class: "error", role: "alert" }, errMsg),
      h("form", { class: "tutor-form", onsubmit: (e) => { e.preventDefault(); sendTutorQuestion(input.value); } },
        input,
        h("button", { class: "button main", type: "submit", disabled: tutorBusy }, tutorBusy ? "Asking…" : "Ask Tutor"))));
    chatList.scrollTop = chatList.scrollHeight;
  }

  async function loadQuiz(targetPage) {
    const key = `${targetPage}:${mode}`;
    if (quizLoadedKey === key) { drawQuiz(); return; }
    const mine = visit;
    try {
      const res = await api(`/docs/${id}/pages/${targetPage}/quiz?mode=${mode}`);
      if (mine !== visit) return;
      quizData = res;
      quizLoadedKey = key;
      quizAnswers = {};
      quizSubmitted = false;
      drawQuiz();
    } catch (error) {
      if (mine === visit) drawQuiz(error.message);
    }
  }

  async function generateQuiz(refresh = false) {
    if (quizBusy) return;
    quizBusy = true;
    drawQuiz();
    try {
      const res = await api(`/docs/${id}/pages/${page}/quiz`, { method: "POST", body: { mode, refresh } });
      quizData = res;
      quizLoadedKey = `${page}:${mode}`;
      quizAnswers = {};
      quizSubmitted = false;
      drawQuiz();
    } catch (error) {
      drawQuiz(error.message);
    } finally {
      quizBusy = false;
    }
  }

  async function submitQuiz() {
    if (!quizData?.questions?.length) return;
    const total = quizData.questions.length;
    const score = quizData.questions.reduce((acc, q, i) => acc + (quizAnswers[i] === q.correct ? 1 : 0), 0);
    quizSubmitted = true;
    drawQuiz();
    try {
      await api(`/docs/${id}/pages/${page}/quiz/attempt`, { method: "POST", body: { score, total } });
      say(`Quiz scored ${score}/${total} — logged to your Voyage Log!`);
    } catch (error) {
      say(error.message);
    }
  }

  function saveQuizQuestionAsCard(item) {
    const boxes = (!ended && now()?.boxes?.length ? now().boxes : [[0.05, 0.05, 0.95, 0.15]]);
    const ans = `${item.options[item.correct]} — ${item.explanation}`;
    keep(() => addCard({ boxes, q: item.q, a: ans, tag: item.exam_tag || "none" }))
      .then((c) => { if (c) say("Saved quiz question as flashcard."); });
  }

  function drawQuiz(errMsg = "") {
    if (quizBusy) {
      quizPane.replaceChildren(h("div", { class: "quiz-pane" },
        h("h2", {}, "Crafting Page Quiz…"),
        h("p", { class: "hint" }, "Your free AI teacher is writing UPSC-style multiple-choice questions from page " + page + ".")));
      return;
    }
    if (!quizData || quizData.status === "empty") {
      quizPane.replaceChildren(h("div", { class: "quiz-pane" },
        h("div", { class: "quiz-head" }, h("h2", {}, "Practice Quiz")),
        h("p", { class: "hint" }, "Test yourself on page " + page + " with AI-generated UPSC-style MCQs. Quizzes are saved locally so retakes work offline and for free."),
        errMsg && h("p", { class: "error", role: "alert" }, errMsg),
        h("button", { class: "button main", type: "button", onclick: () => generateQuiz(false) }, "Generate Quiz for Page " + page)));
      return;
    }
    const questions = quizData.questions || [];
    const answeredAll = questions.length > 0 && questions.every((_, i) => quizAnswers[i] !== undefined);
    const score = questions.reduce((acc, q, i) => acc + (quizAnswers[i] === q.correct ? 1 : 0), 0);

    quizPane.replaceChildren(h("div", { class: "quiz-pane" },
      h("div", { class: "quiz-head" },
        h("h2", {}, quizData.title || `Page ${page} Quiz`),
        h("button", { class: "button plain", type: "button", onclick: () => generateQuiz(true) }, "New quiz")),
      errMsg && h("p", { class: "error", role: "alert" }, errMsg),
      quizSubmitted && h("div", { class: "quiz-score" },
        h("strong", {}, `Score: ${score} / ${questions.length}`),
        h("button", { class: "button", type: "button", onclick: () => { quizAnswers = {}; quizSubmitted = false; drawQuiz(); } }, "Retake")),
      questions.map((item, qIdx) => {
        const picked = quizAnswers[qIdx];
        return h("article", { class: "quiz-card" },
          h("h3", {}, `${qIdx + 1}. ${item.q}`),
          h("div", { class: "quiz-opts" },
            item.options.map((opt, oIdx) => {
              const cls = ["quiz-opt"];
              if (quizSubmitted) {
                if (oIdx === item.correct) cls.push("right");
                else if (picked === oIdx) cls.push("wrong");
              } else if (picked === oIdx) {
                cls.push("right");
              }
              return h("button", {
                class: cls.join(" "),
                type: "button",
                disabled: quizSubmitted,
                onclick: () => { quizAnswers[qIdx] = oIdx; drawQuiz(); },
              }, `${"ABCD"[oIdx]}. ${opt}`);
            })),
          quizSubmitted && h("div", { class: "quiz-exp" },
            h("p", {}, item.explanation),
            h("div", { class: "msg-actions" },
              h("button", { class: "button plain", type: "button", onclick: () => saveQuizQuestionAsCard(item) }, "+ Save as card"))));
      }),
      !quizSubmitted && h("button", { class: "button main", type: "button", disabled: !answeredAll, onclick: submitQuiz },
        answeredAll ? "Check Answers" : `Answer all ${questions.length} questions`)));
  }

  const labelOf = (key) => engines.find((e) => e.id === key)?.label ?? "The teacher";

  function drawState() {
    const heading = (title, ...rest) => lecturePane.replaceChildren(h("div", { class: "state", role: "status" }, h("h1", {}, title), ...rest));
    if (ended) {
      return heading("End of the lesson", h("p", {}, `You reached page ${doc.last}.`),
        h("div", { class: "row" }, h("a", { class: "button main", href: `#/revise/${id}` }, "Revise"), h("a", { class: "button", href: "#/" }, "All documents"),
          h("a", { class: "button", href: `/api/docs/${id}/transcript?mode=${mode}` }, "Download notes"),
          h("button", { class: "button", type: "button", onclick: () => { playing = true; open(doc.first); } }, "Start again")));
    }
    if (data.status === "trouble") {
      const others = engines.filter((e) => e.installed && e.id !== engine);
      const titles = { limit: `${labelOf(data.engine)} is busy or has reached its limit`, signed_out: `${labelOf(data.engine)} needs you to sign in`,
        offline: "No internet connection", missing: `${labelOf(data.engine)} is not installed` };
      return heading(titles[data.kind] ?? `Page ${data.page} could not be explained`,
        h("p", {}, "Pages that are ready still play. Try again, or let another teacher go on from here."),
        h("div", { class: "row" },
          h("button", { class: "button main", type: "button", onclick: async () => { await api(`/docs/${id}/retry`, { method: "POST" }).catch(() => {}); poll(); } }, "Try again"),
          others.map((e) => h("button", { class: "button", type: "button", onclick: () => useEngine(e.id) }, `Use ${e.label}`))),
        h("details", {}, h("summary", {}, "Details"), data.message));
    }
    if (data.status === "lost") return heading("Connection lost", h("p", {}, data.message));
    const busy = data.busy;
    const stale = (data.seconds || 0) > 240
      ? " This is taking unusually long — some teachers are busy or slow, and a page gives up after about 7 minutes. You can switch teacher above."
      : "";
    const text = data.status !== "working"
      ? busy ? `Waiting its turn — the teacher is busy with page ${busy.page} (${busy.stage}, ${busy.seconds} s so far). Pages are made one at a time, so this one follows next.`
             : "It is next in line."
      : data.stage === "reading" ? `Finding the text on the page. ${data.seconds ? `${data.seconds} s so far.` : ""}${stale}`
      : `${labelOf(engine)} is explaining it${doc.effort ? ` (${doc.effort} effort)` : ""}. This usually takes about half a minute. ${data.seconds ? `${data.seconds} s so far.` : ""}${stale}`;
    heading(`Preparing page ${page}`, h("p", {}, text));
  }

  function drawSteps() {
    const list = data.status === "ready" ? data.steps : [];
    if (steps.children.length !== list.length) {
      steps.replaceChildren(...list.map((s, n) => h("button", { type: "button", title: s.heading, "aria-label": `Step ${n + 1}: ${s.heading}`, onclick: () => go(n) }, h("i", {}, h("b")))));
    }
    list.forEach((s, n) => {
      const el = steps.children[n];
      el.className = `${n === step && !ended ? "now" : ""} ${s.audio || data.voice_trouble ? "" : "late"}`;
      el.toggleAttribute("aria-current", n === step);
      if (n !== step) el.querySelector("b").style.width = n < step ? "100%" : "0";
    });
  }

  function drawButtons() {
    const active = playing && !ended;
    playButton.replaceChildren(icon(active ? "pause" : "play"));
    playButton.title = `${active ? "Pause" : "Play"} (Space)`;
    playButton.setAttribute("aria-label", playButton.title);
    muteButton.replaceChildren(icon(muted ? "muted" : "sound"));
    muteButton.title = `${muted ? "Unmute" : "Mute"} (M)`;
    muteButton.setAttribute("aria-label", muteButton.title);
    zoomButton.title = zoomed() ? "Show the whole page (Z)" : "Zoom in and follow the lecture (Z)";
    zoomButton.setAttribute("aria-label", zoomButton.title);
    zoomButton.setAttribute("aria-pressed", String(zoomed()));
    speeds.value = String(speed);
    teacher.value = engine;
    voiceSelect.value = doc.voice || "heart";
    teacher.title = `Teacher: ${engines.find((e) => e.id === engine)?.label ?? engine}${doc.model ? ` (${doc.model})` : ""}. Pages not ready yet will use it`;
    notesLink.href = `/api/docs/${id}/transcript?mode=${mode}`;
    boardButton.title = theater ? "Show the side panel (T)" : "Hide the side panel (T)";
    pageInput.value = page;
    modes.forEach((b, n) => b.setAttribute("aria-pressed", String(mode === ["quick", "full"][n])));
    repeatButton.disabled = !now() || ended;
    backButton.disabled = !ended && page === doc.first && step === 0;
    nextButton.disabled = ended;
  }

  function draw() {
    pan = { x: 0, y: 0 };
    fit();
    steps.replaceChildren();
    drawSteps();
    drawSpotlight();
    if (data.status === "ready" && !ended) drawBoard();
    else drawState();
    drawButtons();
    drawMeter();
  }

  // ------------------------------------------------------------------- keys
  function keys(event) {
    if (event.ctrlKey || event.metaKey || event.altKey || event.target.closest("input, select, textarea, dialog")) return;
    const action = {
      " ": toggle, ArrowLeft: () => (event.shiftKey ? turn(-1) : move(-1)), ArrowRight: () => (event.shiftKey ? turn(1) : move(1)),
      r: repeat, m: mute, z: zoom, h: highlightStep, c: clipStep, Escape: selection ? unselect : null,
      f: fullscreen, t: toggleTheater,
      l: () => { loopStep = !loopStep; saved.set("loop", loopStep ? "yes" : "no"); applyView(); },
      "[": () => stepSpeed(-1), "]": () => stepSpeed(1), "0": () => setSpeed(1),
      "+": () => setCap(capScale + 0.1), "=": () => setCap(capScale + 0.1), "-": () => setCap(capScale - 0.1),
      "?": showHelp,
    }[event.key.length === 1 ? event.key.toLowerCase() : event.key];
    if (!action) return;
    if (event.key === " " && event.target.matches("button, a, summary")) return; // the key presses that button
    event.preventDefault();
    action();
  }
  addEventListener("keydown", keys);
  // After a mouse click the keys belong to the lecture again, not to the button.
  root.firstChild.addEventListener("click", (event) => { if (event.detail) event.target.closest("button")?.blur(); });

  open(page, step);
  return () => {
    visit++;
    silence();
    clearTimeout(pollTimer);
    clearTimeout(toastTimer);
    audio.removeAttribute("src");
    removeEventListener("keydown", keys);
    resizer.disconnect();
  };
}
