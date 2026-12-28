// Small helpers shared by the screens.

/** Make an element. Text is always added as text, never as HTML. */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) el.addEventListener(name.slice(2), value);
    else if (name === "class") el.className = value;
    else if (name in el && typeof value !== "string") el[name] = value;
    else el.setAttribute(name, value === true ? "" : value);
  }
  el.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

export function svg(tag, props = {}, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(props)) el.setAttribute(name, value);
  el.append(...children);
  return el;
}

const PATHS = {
  play: "M8 5v14l11-7z",
  pause: "M7 5h4v14H7zM13 5h4v14h-4z",
  back: "M6 6h2v12H6zM20 6v12l-10-6z",
  next: "M16 6h2v12h-2zM4 6v12l10-6z",
  repeat: "M12 5V1L7 6l5 5V7a5 5 0 1 1-5 5H5a7 7 0 1 0 7-7z",
  sound: "M4 9v6h4l5 5V4L8 9zM16 8.5a4 4 0 0 1 0 7zM15 4.2v2.1a6 6 0 0 1 0 11.4v2.1a8 8 0 0 0 0-15.6z",
  zoom: "M10 3a7 7 0 1 0 4.3 12.5l5.1 5.1 1.4-1.4-5.1-5.1A7 7 0 0 0 10 3zm0 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10zM9 7v2H7v2h2v2h2v-2h2V9h-2V7z",
  expand: "M4 9V4h5v2H6v3zM15 4h5v5h-2V6h-3zM20 15v5h-5v-2h3v-3zM9 20H4v-5h2v3h3z",
  board: "M3 5h18a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zm12 2v10h5V7zm-11 0v10h9V7z",
  muted: "M4 9v6h4l5 5V4L8 9zM21 9.4 19.6 8 17.5 10.1 15.4 8 14 9.4l2.1 2.1L14 13.6l1.4 1.4 2.1-2.1 2.1 2.1 1.4-1.4-2.1-2.1z",
};

export function icon(name) {
  return svg("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, svg("path", { d: PATHS[name] }));
}

/** Seconds as a clock: 4:05, or 1:02:09 past an hour. */
export function clock(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  const hours = Math.floor(s / 3600), minutes = Math.floor((s % 3600) / 60), rest = s % 60;
  const two = (n) => String(n).padStart(2, "0");
  return hours ? `${hours}:${two(minutes)}:${two(rest)}` : `${minutes}:${two(rest)}`;
}

/** Seconds in words: 45 s, 12 min, 1 h 05 min. */
export function spoken(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  if (s < 60) return `${s} s`;
  const minutes = Math.round(s / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")} min`;
}

/** A button that deletes something. The first click only asks. */
export function removeButton(question, action) {
  let timer = 0;
  const el = h("button", { class: "button plain", type: "button", onclick: () => {
    if (timer) { clearTimeout(timer); timer = 0; el.textContent = "Remove"; action(); return; }
    el.textContent = question;
    timer = setTimeout(() => { timer = 0; el.textContent = "Remove"; }, 4000);
  } }, "Remove");
  return el;
}

/** Two lists of boxes that mark the same place. */
export const samePlace = (a, b) => JSON.stringify(a) === JSON.stringify(b);

let layer = 0;

/** Everything but these boxes darkened. The parent needs a 0 to 1000 viewBox. */
export function spotlight(boxes) {
  const name = `spot-${++layer}`;
  return svg("g", {},
    svg("mask", { id: name, maskUnits: "userSpaceOnUse", x: 0, y: 0, width: 1000, height: 1000 },
      svg("rect", { width: 1000, height: 1000, fill: "#fff" }), ...boxes.map((b) => boxRect(b, { fill: "#000" }))),
    svg("rect", { class: "dim", width: 1000, height: 1000, mask: `url(#${name})` }));
}

export function boxRect(box, extra, pad = 5) {
  return svg("rect", { x: box[0] * 1000 - pad, y: box[1] * 1000 - pad, width: (box[2] - box[0]) * 1000 + pad * 2,
    height: (box[3] - box[1]) * 1000 + pad * 2, rx: 4, ry: 5, ...extra });
}

export async function api(path, options = {}) {
  const { body, ...rest } = options;
  const init = { ...rest };
  if (body instanceof FormData) init.body = body;
  else if (body) {
    init.body = JSON.stringify(body);
    init.headers = { "Content-Type": "application/json" };
  }
  let reply;
  try {
    reply = await fetch(`/api${path}`, init);
  } catch {
    throw new Error("The app is not answering. Check that it is still running in the terminal.");
  }
  if (reply.status === 204) return null;
  const data = await reply.json().catch(() => null);
  if (!reply.ok) {
    const error = new Error(typeof data?.detail === "string" ? data.detail : "That did not work.");
    error.status = reply.status;
    throw error;
  }
  return data;
}
