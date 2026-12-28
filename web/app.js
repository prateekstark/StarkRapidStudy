import { facts } from "./facts.js";
import { h } from "./kit.js";
import { library, setup } from "./library.js";
import { player } from "./player.js";
import { recall } from "./recall.js";
import { revise } from "./revise.js";
import { frame, openSearch } from "./shell.js";

const root = document.getElementById("app");
let leave = null;
let visit = 0;

/** Every screen answers with a function that ends it, or with nothing. */
const SCREENS = {
  "": (place) => library(place),
  play: (place, here, id, page, spot) => player(place, id, here, { view: "listen", page: Number(page), spot }),
  read: (place, here, id, page, spot) => player(place, id, here, { view: "read", page: Number(page), spot }),
  setup: (place, _, id) => setup(place, id),
  sheet: (place, _, id) => facts(place, id),
  test: (place, _, id, first, last) => recall(place, id, first, last),
  revise: (place, _, id) => revise(place, id),
};

async function show() {
  const mine = ++visit;
  leave?.();
  leave = null;
  document.querySelector("dialog[open]")?.close();
  const [, screen = "", ...rest] = location.hash.split("/");
  // A screen draws in a place of its own. One that is slow to load can then never replace a newer one.
  const place = h("div");
  try {
    const stop = await (SCREENS[screen] ?? SCREENS[""])(place, () => mine === visit, ...rest);
    if (mine !== visit) return void stop?.();
    leave = stop;
    root.replaceChildren(place);
    scrollTo(0, 0);
  } catch (error) {
    if (mine !== visit) return;
    console.error(error);
    root.replaceChildren(...frame("", h("main", { class: "sheet" }, h("h1", {}, "This did not open"),
      h("p", { class: "lead" }, error.message), h("a", { class: "button", href: "#/" }, "Go to the library"))));
  }
}

addEventListener("hashchange", show);
addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") { event.preventDefault(); openSearch(); }
});
show();
