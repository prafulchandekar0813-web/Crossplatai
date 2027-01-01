// Admin > Site: edit the public Home page. Brand, menu (with dropdowns), headline and Build button, pages, footer.
import { api } from "./api.js";
import { h, icon, toast, confirmDialog } from "./dom.js";

const clone = (x) => JSON.parse(JSON.stringify(x));
const isCustom = (to) => to && to !== "home" && to !== "build" && !String(to).startsWith("page:");

export async function siteTab(body, { onSaved } = {}) {
  let data;
  try { data = await api("/api/admin/site"); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
  const lim = data.limits;
  let d = clone(data.site);
  const root = h("div", { class: "site-admin" });
  body.append(root);

  const text = (label, get, set, { help, max, area, rows } = {}) => {
    const id = "s-" + Math.random().toString(36).slice(2, 8);
    const input = area ? h("textarea", { id, rows: String(rows || 4), maxlength: max ? String(max) : null }, get() || "") : h("input", { id, type: "text", value: get() || "", maxlength: max ? String(max) : null });
    input.addEventListener("input", () => set(input.value));
    return h("div", { class: "field" }, h("label", { for: id }, label), input, help ? h("span", { class: "help" }, help) : null);
  };

  const move = (arr, i, dir) => { const j = i + dir; if (j < 0 || j >= arr.length) return; [arr[i], arr[j]] = [arr[j], arr[i]]; draw(); };
  const tools = (arr, i, extra) => h("div", { class: "site-tools" },
    h("button", { class: "icon-btn", title: "Move up", "aria-label": "Move up", disabled: i === 0 || null, onclick: () => move(arr, i, -1) }, icon("up")),
    h("button", { class: "icon-btn", title: "Move down", "aria-label": "Move down", disabled: i === arr.length - 1 || null, onclick: () => move(arr, i, 1) }, icon("down")),
    extra,
    h("button", { class: "icon-btn", title: "Delete", "aria-label": "Delete", onclick: () => { arr.splice(i, 1); draw(); } }, icon("trash")));

  // one "name + where it goes" row, used for menu items, dropdown items and footer links
  const linkRow = (item, arr, i, { dropdown = false } = {}) => {
    const pages = d.pages.filter((p) => p.slug);
    const choice = isCustom(item.to) ? "url" : (item.to || "home");
    const url = h("input", { type: "text", value: isCustom(item.to) ? item.to : "", placeholder: "https://example.com", hidden: choice !== "url", "aria-label": "Address", maxlength: "400" });
    url.addEventListener("input", () => { item.to = url.value.trim(); });
    const sel = h("select", { "aria-label": "Goes to" },
      h("option", { value: "home", selected: choice === "home" ? "" : null }, "Home page"),
      h("option", { value: "build", selected: choice === "build" ? "" : null }, "Workbench (Build)"),
      ...pages.map((p) => h("option", { value: "page:" + p.slug, selected: choice === "page:" + p.slug ? "" : null }, "Page: " + (p.title || p.slug))),
      h("option", { value: "url", selected: choice === "url" ? "" : null }, "Another address…"));
    sel.addEventListener("change", () => {
      if (sel.value === "url") { item.to = url.value.trim() || "https://"; url.value = item.to; url.hidden = false; url.focus(); }
      else { item.to = sel.value; url.hidden = true; }
    });
    const name = h("input", { type: "text", value: item.label || "", placeholder: "Name", "aria-label": "Name", maxlength: "30" });
    name.addEventListener("input", () => { item.label = name.value; });
    const toDropdown = dropdown ? null : h("button", { class: "btn small", title: "Turn this item into a dropdown that holds more links", onclick: () => { arr[i] = { label: item.label || "Menu", children: [{ label: item.label || "Link", to: item.to || "home" }] }; draw(); } }, "Make dropdown");
    return h("div", { class: "site-row" }, name, sel, url, tools(arr, i, toDropdown));
  };

  const navBlock = () => {
    const rows = d.nav.map((item, i) => {
      if (!item.children) return linkRow(item, d.nav, i);
      const name = h("input", { type: "text", value: item.label || "", placeholder: "Dropdown name", "aria-label": "Dropdown name", maxlength: "30" });
      name.addEventListener("input", () => { item.label = name.value; });
      const kids = item.children.map((c, j) => linkRow(c, item.children, j, { dropdown: true }));
      return h("div", { class: "site-drop" },
        h("div", { class: "site-row head" }, h("span", { class: "tag accent" }, "Dropdown"), name, tools(d.nav, i, h("button", { class: "btn small", title: "Turn back into a single link", onclick: () => { const first = item.children[0] || { to: "home" }; d.nav[i] = { label: item.label, to: first.to }; draw(); } }, "Make single link"))),
        h("div", { class: "site-kids" }, ...kids,
          h("button", { class: "btn small", disabled: item.children.length >= lim.children || null, onclick: () => { item.children.push({ label: "New link", to: "home" }); draw(); } }, icon("plus"), "Add to dropdown")));
    });
    return h("section", { class: "site-card" }, h("h3", null, "Menu bar"),
      h("p", { class: "muted" }, "Shown at the top of the Home page, just left of the Log in button. A dropdown opens a short list of links."),
      ...rows,
      h("div", { class: "site-add" },
        h("button", { class: "btn small", disabled: d.nav.length >= lim.nav || null, onclick: () => { d.nav.push({ label: "New item", to: "home" }); draw(); } }, icon("plus"), "Add menu item"),
        h("button", { class: "btn small", disabled: d.nav.length >= lim.nav || null, onclick: () => { d.nav.push({ label: "More", children: [{ label: "New link", to: "home" }] }); draw(); } }, icon("plus"), "Add dropdown"),
        h("span", { class: "faint" }, `${d.nav.length} of ${lim.nav}`)));
  };

  const pagesBlock = () => h("section", { class: "site-card" }, h("h3", null, "Pages"),
    h("p", { class: "muted" }, "Simple text pages the menu and footer can open. In the text, start a line with “# ” for a heading and “- ” for a bullet; leave a blank line between paragraphs."),
    ...d.pages.map((p, i) => {
      const slug = h("input", { type: "text", value: p.slug, maxlength: "40", "aria-label": "Page address", placeholder: "page-address" });
      let before = p.slug;
      slug.addEventListener("input", () => { p.slug = slug.value.trim().toLowerCase(); });
      slug.addEventListener("change", () => {       // keep every link that pointed at the old address working
        const rename = (item) => { if (item.to === "page:" + before) item.to = "page:" + p.slug; (item.children || []).forEach(rename); };
        if (before && p.slug && before !== p.slug) { d.nav.forEach(rename); d.footer.columns.forEach((c) => c.links.forEach(rename)); }
        before = p.slug; draw();
      });
      const title = h("input", { type: "text", value: p.title, maxlength: "80", "aria-label": "Page title", placeholder: "Title" });
      title.addEventListener("input", () => { p.title = title.value; });
      const bodyEl = h("textarea", { rows: "6", maxlength: "8000", "aria-label": "Page text" }, p.body || "");
      bodyEl.addEventListener("input", () => { p.body = bodyEl.value; });
      return h("div", { class: "site-page" },
        h("div", { class: "site-row head" }, title, h("span", { class: "faint" }, "#/page/"), slug, tools(d.pages, i)), bodyEl);
    }),
    h("div", { class: "site-add" }, h("button", { class: "btn small", disabled: d.pages.length >= lim.pages || null, onclick: () => {
      let n = d.pages.length + 1; while (d.pages.some((p) => p.slug === "page-" + n)) n++;
      d.pages.push({ slug: "page-" + n, title: "New page", body: "# Heading\nWrite your text here." }); draw();
    } }, icon("plus"), "Add page"), h("span", { class: "faint" }, `${d.pages.length} of ${lim.pages}`)));

  const footerBlock = () => h("section", { class: "site-card" }, h("h3", null, "Footer"),
    text("Short text under the name", () => d.footer.about, (v) => { d.footer.about = v; }, { max: 240, area: true, rows: 2 }),
    ...d.footer.columns.map((c, i) => {
      const title = h("input", { type: "text", value: c.title, placeholder: "Column title", "aria-label": "Column title", maxlength: "30" });
      title.addEventListener("input", () => { c.title = title.value; });
      return h("div", { class: "site-drop" }, h("div", { class: "site-row head" }, h("span", { class: "tag" }, "Column"), title, tools(d.footer.columns, i)),
        h("div", { class: "site-kids" }, ...c.links.map((l, j) => linkRow(l, c.links, j, { dropdown: true })),
          h("button", { class: "btn small", disabled: c.links.length >= lim.links || null, onclick: () => { c.links.push({ label: "New link", to: "home" }); draw(); } }, icon("plus"), "Add link")));
    }),
    h("div", { class: "site-add" }, h("button", { class: "btn small", disabled: d.footer.columns.length >= lim.columns || null, onclick: () => { d.footer.columns.push({ title: "New column", links: [] }); draw(); } }, icon("plus"), "Add column")),
    text("Copyright line", () => d.footer.copyright, (v) => { d.footer.copyright = v; }, { max: 120, help: "{year} becomes the current year." }));

  function draw() {
    const save = h("button", { class: "btn primary", onclick: async () => {
      save.disabled = true;
      try { d = clone((await api("/api/admin/site", { method: "PUT", body: d })).site); toast("Saved. The Home page is updated."); if (onSaved) await onSaved(); draw(); }
      catch (e) { toast(e.message, { kind: "bad", timeout: 12000 }); save.disabled = false; }
    } }, "Save");
    const reset = h("button", { class: "btn danger", onclick: async () => {
      if (!(await confirmDialog("Reset the Home page?", "The menu, headline, pages and footer go back to the starting version.", "Reset", true))) return;
      try { d = clone((await api("/api/admin/site/reset", { method: "POST" })).site); toast("Home page reset."); if (onSaved) await onSaved(); draw(); } catch (e) { toast(e.message, { kind: "bad" }); }
    } }, "Reset to default");
    root.replaceChildren(
      h("section", { class: "site-card" }, h("h3", null, "Name"),
        text("Name (top left)", () => d.brand.name, (v) => { d.brand.name = v; }, { max: 40 }),
        text("Subtext under the name", () => d.brand.tagline, (v) => { d.brand.tagline = v; }, { max: 80 })),
      navBlock(),
      h("section", { class: "site-card" }, h("h3", null, "Headline"),
        h("p", { class: "muted" }, "The big text on the left of the Home page, with the button that opens the workbench."),
        text("Headline", () => d.hero.headline, (v) => { d.hero.headline = v; }, { max: 140 }),
        text("Text under the headline", () => d.hero.sub, (v) => { d.hero.sub = v; }, { max: 400, area: true, rows: 3 }),
        text("Button text", () => d.hero.button, (v) => { d.hero.button = v; }, { max: 24 })),
      pagesBlock(), footerBlock(),
      h("div", { class: "site-actions" }, save, h("a", { class: "btn", href: "#/home" }, "View Home page"), reset));
  }
  draw();
}
