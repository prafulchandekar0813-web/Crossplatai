// The public Home page: brand and menu on top, a headline with the Build button, simple pages, and a footer.
// Everything comes from the site settings the admin edits (state.site). Text is only ever set as text, never as HTML.
import { h, icon, brandMark } from "./dom.js";
import { fillAvatar, planPill } from "./avatar.js";

export function hrefFor(to) {
  if (to === "home") return "#/home";
  if (to === "build") return "#/chat";
  if (typeof to === "string" && to.startsWith("page:")) return "#/page/" + to.slice(5);
  return to || "#/home";
}
const external = (href) => /^https?:/i.test(href);

function linkEl(item, cls = "") {
  const href = hrefFor(item.to);
  return h("a", { class: cls, href, target: external(href) ? "_blank" : null, rel: external(href) ? "noopener noreferrer" : null }, item.label);
}

// A page body is plain text: "# Heading" lines, "- item" lines, and paragraphs separated by blank lines.
export function pageBody(text) {
  const out = [];
  let list = null;
  for (const block of String(text || "").split(/\n{2,}/)) {
    let para = [];
    const flush = () => { if (para.length) { out.push(h("p", null, para.join(" "))); para = []; } };
    for (const line of block.split("\n")) {
      const t = line.trim();
      if (!t) continue;
      if (t.startsWith("# ")) { flush(); list = null; out.push(h("h2", null, t.slice(2))); }
      else if (t.startsWith("- ")) { flush(); if (!list) { list = h("ul", null); out.push(list); } list.append(h("li", null, t.slice(2))); }
      else { list = null; para.push(t); }
    }
    flush(); list = null;
  }
  return out;
}

// The drawing beside the headline plays a short story on a loop: a prompt is typed, the cursor presses Build, the steps tick off and the phone
// fills in. It follows the pointer a little (tilt), and a click replays it. With reduced motion it stays as the finished picture.
const DEVICES = () => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 520 400");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "home-art run");
  svg.innerHTML = `
    <rect x="20" y="40" width="360" height="270" rx="16" class="art-panel"/>
    <rect x="20" y="40" width="360" height="36" rx="16" class="art-bar"/>
    <circle cx="44" cy="58" r="5" class="art-dot"/><circle cx="62" cy="58" r="5" class="art-dot"/><circle cx="80" cy="58" r="5" class="art-dot"/>
    <rect x="44" y="96" width="246" height="42" rx="11" class="art-ghost"/>
    <rect x="58" y="113" width="170" height="8" rx="4" class="art-line strong art-type"/>
    <g class="art-caret-move"><rect x="58" y="108" width="2.5" height="18" rx="1" class="art-accent art-caret"/></g>
    <g class="art-btn"><rect x="44" y="154" width="104" height="34" rx="10" class="art-accent"/><rect x="70" y="168" width="52" height="6" rx="3" class="art-label"/></g>
    <rect x="160" y="154" width="98" height="34" rx="10" class="art-ghost"/>
    <g class="art-step s1"><circle cx="52" cy="220" r="6" class="art-accent"/><rect x="68" y="216" width="150" height="8" rx="4" class="art-line"/></g>
    <g class="art-step s2"><circle cx="52" cy="244" r="6" class="art-accent"/><rect x="68" y="240" width="190" height="8" rx="4" class="art-line"/></g>
    <g class="art-step s3"><circle cx="52" cy="268" r="6" class="art-accent"/><rect x="68" y="264" width="120" height="8" rx="4" class="art-line"/></g>
    <rect x="300" y="96" width="196" height="296" rx="28" class="art-panel front"/>
    <rect x="378" y="108" width="40" height="6" rx="3" class="art-line"/>
    <rect x="320" y="136" width="156" height="84" rx="14" class="art-accent soft art-in p1"/>
    <g class="art-in p2"><rect x="320" y="234" width="104" height="12" rx="6" class="art-line strong"/><rect x="320" y="256" width="156" height="9" rx="4.5" class="art-line"/><rect x="320" y="274" width="130" height="9" rx="4.5" class="art-line"/></g>
    <rect x="320" y="308" width="156" height="34" rx="10" class="art-accent art-in p3"/>
    <rect x="388" y="372" width="60" height="5" rx="2.5" class="art-line"/>
    <g class="art-live"><rect x="410" y="118" width="62" height="24" rx="12" class="art-ok"/><path d="M421 130l4 4 7-8" class="art-tick"/><rect x="437" y="127" width="25" height="6" rx="3" class="art-label"/></g>
    <g class="art-cursor"><path d="M0 0v17l4.6-4 3.4 7.4 2.8-1.3-3.3-7.2H15z"/></g>`;
  return svg;
};

// Previous / next at the foot of a page that sits in a menu group (Docs): the order is the order of that dropdown.
function pageArrows(site, page) {
  const here = "#/page/" + page.slug;
  const group = (site.nav || []).find((item) => item.children && item.children.some((c) => hrefFor(c.to) === here));
  if (!group) return null;
  const pages = group.children.map((c) => ({ href: hrefFor(c.to), label: c.label })).filter((c) => c.href.startsWith("#/page/"));
  const at = pages.findIndex((c) => c.href === here);
  if (pages.length < 2 || at < 0) return null;
  const prev = pages[at - 1], next = pages[at + 1];
  const side = (p, dir) => p ? h("a", { class: "page-step " + dir, href: p.href, rel: dir === "prev" ? "prev" : "next" },
    h("small", null, dir === "prev" ? "← Previous" : "Next →"), h("span", null, p.label)) : h("span", { class: "page-step none" });
  return h("nav", { class: "page-steps", "aria-label": group.label + " pages" }, side(prev, "prev"), side(next, "next"));
}

function liveArt(box) {      // tilt towards the pointer, replay on click
  const art = box.querySelector(".home-art");
  if (!art || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  box.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch") return;
    const r = box.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
    art.style.setProperty("--rx", (-y * 7).toFixed(2) + "deg");
    art.style.setProperty("--ry", (x * 9).toFixed(2) + "deg");
  });
  box.addEventListener("pointerleave", () => { art.style.setProperty("--rx", "0deg"); art.style.setProperty("--ry", "0deg"); });
  box.addEventListener("click", () => { art.classList.remove("run"); void art.getBoundingClientRect(); art.classList.add("run"); });
}

// ctx: { site, user, page (slug or null), onTheme(), onSignIn(), onSignOut(), isDark() }
export function homeView(ctx) {
  const { site, user } = ctx;
  const brand = site.brand;
  const isAdmin = user && user.role === "admin";
  const el = h("div", { class: "home" });

  // ---- header
  const navList = h("nav", { class: "home-nav", id: "home-nav", "aria-label": "Main" });
  const openMenus = new Set();
  const closeAll = () => { for (const m of openMenus) { m.hidden = true; m.parentElement.querySelector("button").setAttribute("aria-expanded", "false"); } openMenus.clear(); };
  for (const item of site.nav) {
    if (item.children && item.children.length) {
      const menu = h("div", { class: "home-menu", role: "menu", hidden: true }, ...item.children.map((c) => { const a = linkEl(c); a.setAttribute("role", "menuitem"); return a; }));
      const btn = h("button", { class: "home-link", "aria-haspopup": "menu", "aria-expanded": "false", onclick: (e) => {
        e.stopPropagation();
        const wasOpen = !menu.hidden;
        closeAll();
        if (!wasOpen) { menu.hidden = false; btn.setAttribute("aria-expanded", "true"); openMenus.add(menu); }
      } }, item.label, icon("chevron", "chev"));
      if (ctx.page && item.children.some((c) => hrefFor(c.to) === "#/page/" + ctx.page)) btn.classList.add("current");
      navList.append(h("div", { class: "home-drop" }, btn, menu));
    } else {
      const a = linkEl(item, "home-link");
      const target = hrefFor(item.to);
      if ((target === "#/home" && !ctx.page) || (ctx.page && target === "#/page/" + ctx.page)) a.setAttribute("aria-current", "page");
      navList.append(a);
    }
  }

  const accountMenu = user ? h("div", { class: "home-menu account", role: "menu", hidden: true },
    h("div", { class: "who" }, h("b", null, user.user_id), planPill(user)),
    h("a", { role: "menuitem", href: "#/chat" }, "Open workbench"),
    h("a", { role: "menuitem", href: "#/profile" }, "Profile"),
    h("a", { role: "menuitem", href: "#/subscription" }, "Subscription"),
    isAdmin ? h("a", { role: "menuitem", href: "#/admin" }, "Admin") : null,
    h("button", { role: "menuitem", onclick: ctx.onSignOut }, icon("logout"), "Log out")) : null;
  const profileBtn = user ? h("button", { class: "home-avatar", "aria-label": "Account menu", "aria-haspopup": "menu", "aria-expanded": "false", title: user.user_id, onclick: (e) => {
    e.stopPropagation();
    const wasOpen = !accountMenu.hidden;
    closeAll();
    if (!wasOpen) { accountMenu.hidden = false; profileBtn.setAttribute("aria-expanded", "true"); openMenus.add(accountMenu); }
  } }) : null;
  if (profileBtn) fillAvatar(profileBtn, user);
  const account = user ? h("div", { class: "home-drop account-drop" }, profileBtn, accountMenu)
    : h("button", { class: "btn primary home-login", onclick: ctx.onSignIn }, "Log in");

  const themeBtn = h("button", { class: "icon-btn home-theme", title: "Switch light / dark", "aria-label": "Switch light or dark theme", onclick: ctx.onTheme }, icon("moon"));
  const burger = h("button", { class: "icon-btn home-burger", "aria-label": "Menu", "aria-controls": "home-nav", "aria-expanded": "false", onclick: () => {
    const open = el.classList.toggle("nav-open");
    burger.setAttribute("aria-expanded", String(open));
  } }, icon("menu"));

  const bar = h("header", { class: "home-bar" }, h("div", { class: "home-bar-in" },
    h("a", { class: "home-brand", href: "#/home", "aria-label": brand.name + " home" }, brandMark(),
      h("span", { class: "home-brand-text" }, h("b", null, brand.name), brand.tagline ? h("small", null, brand.tagline) : null)),
    navList, h("div", { class: "home-actions" }, themeBtn, account, burger)));

  // ---- body
  let main;
  const page = ctx.page ? site.pages.find((p) => p.slug === ctx.page) : null;
  if (ctx.page && !page) {
    main = h("main", { class: "home-page" }, h("div", { class: "home-page-in" }, h("h1", null, "Page not found"), h("p", null, "That page does not exist."), h("a", { class: "btn", href: "#/home" }, "Back to Home")));
  } else if (page) {
    main = h("main", { class: "home-page" }, h("article", { class: "home-page-in" }, h("h1", null, page.title), ...pageBody(page.body), pageArrows(site, page)));
  } else {
    const hero = site.hero;
    main = h("main", { class: "home-hero" }, h("div", { class: "home-hero-in" },
      h("div", { class: "home-copy" },
        h("h1", null, hero.headline),
        hero.sub ? h("p", { class: "home-sub" }, hero.sub) : null,
        h("div", { class: "home-cta" }, h("a", { class: "btn primary big", href: "#/chat" }, hero.button, icon("send")),
          h("span", { class: "home-platforms" }, "Web · Android · Windows"))),
      (() => { const v = h("div", { class: "home-visual", title: "Click to replay" }, DEVICES()); liveArt(v); return v; })()));
  }

  // ---- footer
  const f = site.footer;
  const year = String(new Date().getFullYear());
  const foot = h("footer", { class: "home-foot" }, h("div", { class: "home-foot-in" },
    h("div", { class: "home-foot-top" },
      h("div", { class: "home-foot-brand" }, h("div", { class: "home-brand static" }, brandMark(), h("span", { class: "home-brand-text" }, h("b", null, brand.name), brand.tagline ? h("small", null, brand.tagline) : null)),
        f.about ? h("p", null, f.about) : null),
      ...f.columns.map((c) => h("div", { class: "home-foot-col" }, h("h3", null, c.title), ...c.links.map((l) => linkEl(l))))),
    h("div", { class: "home-foot-bottom" }, h("span", null, (f.copyright || "").replace(/\{year\}/g, year)))));

  el.append(bar, main, foot);
  el.addEventListener("click", closeAll);
  el.addEventListener("keydown", (e) => { if (e.key === "Escape") closeAll(); });
  navList.addEventListener("click", (e) => { if (e.target.closest("a")) el.classList.remove("nav-open"); });
  document.title = (page ? page.title + " · " : "") + brand.name;
  return el;
}
