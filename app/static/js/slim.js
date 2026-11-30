// The slim view of the pages that fill the window, the editor and a review's
// Files view (docs/DESIGN.md §13). One bar takes the place of the app's
// header, the paper's tabs and the page's own header, and the footer goes.
// For small screens, where those take a large part of the height.
//
//   const bar = slimBar({ crumbs, tabs, label, compact })
//     crumbs   [{text, href}] after the logo, the last one without href
//     tabs     [{text, icon, href, current, extra}] links to the page's views
//     label    what the tabs are, for screen readers
//     compact  the tabs show only their icons, except the current one
//
// A "Slim view" button in the app's header turns it on, and the same button
// in the bar turns it off. The choice is remembered in the browser, once for
// all the pages that have it. The page puts the bar above its content. The
// router's onLeave takes the button and the slim view away again.

import { h } from "./dom.js";
import { icon } from "./icons.js";
import { onLeave } from "./router.js";

const KEY = "meertex.slim";
// Where the review's Files view kept it before the editor had it too.
const OLD_KEY = "meertex.review.slim";
const CLASS = "is-slim";

function stored() {
  try {
    return (localStorage.getItem(KEY) ?? localStorage.getItem(OLD_KEY)) === "on";
  } catch {
    return false;
  }
}

export function slimBar({ crumbs = [], tabs = [], label = "Views", compact = false }) {
  const buttons = [];
  const show = (on) => {
    document.body.classList.toggle(CLASS, on);
    buttons.forEach((b) => b.setAttribute("aria-pressed", String(on)));
  };
  const flip = () => {
    const on = !document.body.classList.contains(CLASS);
    show(on);
    try {
      localStorage.setItem(KEY, on ? "on" : "off");
    } catch {
      // Not remembered, which is fine.
    }
  };
  const button = (attrs, ...children) => {
    const b = h("button", { type: "button", "aria-pressed": "false", ...attrs }, ...children);
    b.addEventListener("click", flip);
    buttons.push(b);
    return b;
  };
  const inHeader = button({ class: "btn btn-sm slim-toggle", title: "Slim view: one slim bar instead of the headers, and no footer" },
    icon("fold"), h("span", { class: "hide-sm", text: "Slim view" }));
  const inBar = button({ class: "btn-octicon slim-toggle", "aria-label": "Slim view", title: "Show the full header and the footer again" },
    icon("unfold"));

  const trail = [];
  crumbs.forEach((c, i) => {
    if (i) trail.push(h("span", { class: "sep", text: "/", "aria-hidden": "true" }));
    trail.push(c.href ? h("a", { class: "truncate", href: c.href, text: c.text }) : h("span", { class: "truncate", text: c.text }));
  });
  const bar = h("div", { class: "slim-bar" },
    h("a", { class: "slim-brand", href: "/", "aria-label": "meertex home", title: "Your papers" },
      h("img", { src: "/static/img/logo-192.png", alt: "", width: "20", height: "20" })),
    h("nav", { class: "slim-crumbs", "aria-label": "Breadcrumb" }, trail),
    h("nav", { class: `slim-tabs${compact ? " is-compact" : ""}`, "aria-label": label },
      tabs.map((t) => h("a", {
        class: "slim-tab", href: t.href, "aria-current": t.current ? "page" : null, title: t.text, "aria-label": t.text,
      }, icon(t.icon, { size: 14 }), h("span", { class: "slim-tab-text", text: t.text }), t.extra || null))),
    h("span", { class: "flex-1" }),
    inBar);

  document.getElementById("header-page-actions")?.append(inHeader);
  show(stored());
  onLeave(() => {
    document.body.classList.remove(CLASS);
    inHeader.remove();
  });
  return bar;
}
