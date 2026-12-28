// The cheat sheet: every fact worth remembering from one PDF, on one page.
import { api, choices, h, many } from "./kit.js";
import { frame } from "./shell.js";

const FIGURE = /((?:₹\s?)?\d(?:[\d,.–—-]*\d)?%?)/;

export async function facts(root, id) {
  const { name, pages } = await api(`/docs/${id}/sheet`);
  let tag = "all", wanted = "", hidden = false;
  const host = h("div", { class: "facts" });
  const count = h("p", {});

  /** The text with its figures set apart, covered when the student wants to recall them. */
  const figures = (text) => text.split(FIGURE).filter(Boolean).map((part) => {
    if (!/\d/.test(part)) return part;
    if (!hidden) return h("span", { class: "figure" }, part);
    const cover = h("button", { class: "figure", type: "button", "aria-label": "Show the figure", onclick: () => cover.replaceWith(h("span", { class: "figure shown" }, part)) }, part);
    return cover;
  });

  function draw() {
    const fits = (text) => text.toLowerCase().includes(wanted);
    const shown = pages.map((p) => ({ ...p,
      facts: p.facts.filter((f) => (tag === "all" || f.tag === tag || f.tag === "both") && (fits(f.text) || fits(p.title))),
      highlights: tag === "all" ? p.highlights.filter((t) => fits(t) || fits(p.title)) : [] })).filter((p) => p.facts.length + p.highlights.length);
    count.textContent = `${name}: ${many(shown.reduce((n, p) => n + p.facts.length, 0), "fact")} from ${many(shown.length, "page")}`;
    host.replaceChildren(...shown.map((p) => h("section", {},
      h("h2", {}, h("a", { href: `#/play/${id}/${p.page}`, title: "Open the lecture" }, h("span", {}, String(p.page)), p.title)),
      h("ul", {}, p.highlights.map((t) => h("li", { class: "mine", title: "Highlighted by you" }, figures(t))), p.facts.map((f) => h("li", {}, figures(f.text)))))));
    if (!shown.length) host.append(h("p", { class: "hint" }, pages.length ? "No facts match." : "No page is explained yet. Prepare the PDF first."));
  }

  const cover = h("button", { class: "button", type: "button", "aria-pressed": "false", onclick: () => {
    hidden = !hidden;
    cover.setAttribute("aria-pressed", String(hidden));
    cover.textContent = hidden ? "Show figures" : "Hide figures";
    draw();
  } }, "Hide figures");
  root.replaceChildren(...frame("library", h("main", { class: "sheet wide" },
    h("div", { class: "head" }, h("div", {}, h("h1", {}, "Cheat sheet"), count),
      h("div", { class: "row" }, h("a", { class: "button", href: `#/test/${id}` }, "Test me"), h("a", { class: "button", href: `#/play/${id}` }, "Open the lecture"))),
    h("div", { class: "toolbar" }, h("input", { type: "search", placeholder: "Filter facts", "aria-label": "Filter facts", oninput: (event) => { wanted = event.target.value.trim().toLowerCase(); draw(); } }),
      choices("Exam", [["all", "All"], ["prelims", "Prelims"], ["mains", "Mains"]], tag, (value) => { tag = value; draw(); }),
      cover, h("button", { class: "button", type: "button", onclick: () => print() }, "Print")),
    host)));
  draw();
}
