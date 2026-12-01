// The star on a paper, like a GitHub repository's. A star is yours alone: your
// coauthors star their own papers. The list on the home page filters by it.

import { api, projectUrl } from "./api.js";
import { h } from "./dom.js";
import { icon } from "./icons.js";
import { flashError } from "./ui.js";

// `p` is a project summary. Its `starred` follows the button. `compact` is the
// icon alone for a list row, otherwise a small button with "Star" or "Starred".
export function starButton(p, { compact = false, onChange = null } = {}) {
  const button = h("button", {
    type: "button",
    class: compact ? "btn-octicon star-toggle" : "btn btn-sm star-toggle",
  });
  const paint = () => {
    const on = Boolean(p.starred);
    button.setAttribute("aria-pressed", String(on));
    button.setAttribute("aria-label", on ? `Unstar ${p.name}` : `Star ${p.name}`);
    button.title = on ? "Starred. Click to unstar." : "Star this paper to find it with the Starred filter";
    button.replaceChildren(icon(on ? "star-fill" : "star", { cls: "star-icon" }),
      compact ? "" : h("span", { class: "hide-sm", text: on ? "Starred" : "Star" }));
  };
  paint();
  button.addEventListener("click", async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const want = !p.starred;
    p.starred = want;
    paint();
    button.disabled = true;
    try {
      const summary = await api.put(projectUrl(p.id, "/star"), { starred: want });
      p.starred = Boolean(summary?.starred);
      onChange?.(p.starred);
    } catch (err) {
      p.starred = !want;
      flashError(err);
    } finally {
      button.disabled = false;
      paint();
    }
  });
  return button;
}
