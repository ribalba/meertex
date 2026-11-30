// The slim view of a paper's pages (docs/DESIGN.md, The browser editor). One
// bar takes the place of the app's header and the paper's tabs, and the
// footer goes. On the pages that fill the window, the editor and a review's
// Files view, the page's own header goes too. For small screens, where those
// take a large part of the height.
//
//   const slim = slimBar({ crumbs, tabs, label, compact })
//     crumbs   [{text, href}] after the logo, the last one without href
//     tabs     [{text, icon, href, current, extra}] links to the page's views
//     label    what the tabs are, for screen readers
//     compact  the tabs show only their icons, except the current one
//   slim.el            the bar, which the page puts above its content
//   slim.set(options)  other crumbs and tabs, the same options
//
// A "Slim view" button in the app's header turns it on, and the same button
// in the bar turns it off. The choice is remembered in the browser, once for
// all the pages. The router's onLeave takes the button away again.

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

export function slimBar(options) {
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

  const crumbNav = h("nav", { class: "slim-crumbs", "aria-label": "Breadcrumb" });
  const tabNav = h("nav", { class: "slim-tabs" });
  const set = ({ crumbs = [], tabs = [], label = "Views", compact = false }) => {
    const trail = [];
    crumbs.forEach((c, i) => {
      if (i) trail.push(h("span", { class: "sep", text: "/", "aria-hidden": "true" }));
      trail.push(c.href ? h("a", { class: "truncate", href: c.href, text: c.text }) : h("span", { class: "truncate", text: c.text }));
    });
    crumbNav.replaceChildren(...trail);
    tabNav.className = `slim-tabs${compact ? " is-compact" : ""}`;
    tabNav.setAttribute("aria-label", label);
    tabNav.replaceChildren(...tabs.map((t) => h("a", {
      class: "slim-tab", href: t.href, "aria-current": t.current ? "page" : null, title: t.text, "aria-label": t.text,
    }, icon(t.icon, { size: 14 }), h("span", { class: "slim-tab-text", text: t.text }), t.extra || null)));
  };
  set(options);
  const el = h("div", { class: "slim-bar" },
    h("a", { class: "slim-brand", href: "/", "aria-label": "meertex home", title: "Your papers" },
      h("img", { src: "/static/img/logo-192.png", alt: "", width: "20", height: "20" })),
    crumbNav,
    tabNav,
    h("span", { class: "flex-1" }),
    inBar);

  document.getElementById("header-page-actions")?.append(inHeader);
  show(stored());
  // The class stays when the page goes. The headers only give way while a
  // bar is on the page (app.css), so a page without one has them, and the
  // next tab of the paper does not show them while it loads.
  onLeave(() => inHeader.remove());
  return { el, set };
}
