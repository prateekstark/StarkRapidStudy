import { h } from "./kit.js";
import { library, setup } from "./library.js";
import { player } from "./player.js";
import { revise } from "./revise.js";

const root = document.getElementById("app");
let leave = null;
let visit = 0;

async function show() {
  const mine = ++visit;
  leave?.();
  leave = null;
  document.querySelector("dialog[open]")?.close();
  const [, screen, id, page, card] = location.hash.split("/");
  try {
    if (screen === "play" && id) {
      const stop = await player(root, id, () => mine === visit, { page: Number(page), card });
      if (mine === visit) leave = stop;
      else stop?.();
    } else if (screen === "revise") {
      const stop = await revise(root, id);
      if (mine === visit) leave = stop;
      else stop();
    } else if (screen === "setup" && id) await setup(root, id);
    else await library(root);
  } catch (error) {
    if (mine !== visit) return;
    root.replaceChildren(h("main", { class: "sheet" }, h("h1", {}, "This did not open"),
      h("p", { class: "error" }, error.message), h("p", {}, h("a", { class: "button", href: "#/" }, "All documents"))));
  }
}

addEventListener("hashchange", show);
show();
