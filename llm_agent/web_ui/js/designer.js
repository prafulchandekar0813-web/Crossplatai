"use strict";
const $ = (s, el = document) => el.querySelector(s);
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) { if (k === "class") el.className = v; else if (k.startsWith("on")) el.addEventListener(k.slice(2), v); else if (v === true) el.setAttribute(k, ""); else if (v !== false && v != null) el.setAttribute(k, v); }
  for (const k of kids.flat()) if (k != null && k !== false) el.append(k.nodeType ? k : document.createTextNode(String(k)));
  return el;
};
function toast(text, bad = false) { const t = $("#toast"); t.textContent = text; t.className = bad ? "bad" : ""; t.style.display = "block"; clearTimeout(toast.t); toast.t = setTimeout(() => { t.style.display = "none"; }, bad ? 7000 : 2600); }
async function api(path, method = "GET", body) {
  const init = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) { init.headers["content-type"] = "application/json"; init.body = JSON.stringify(body); }
  let r; try { r = await fetch(path, init); } catch { throw new Error("No connection. Check your internet and try again."); }
  let d = null; try { d = await r.json(); } catch { /* no body */ }
  if (r.status === 401) { location.href = "/"; throw new Error("Please sign in."); }
  if (!r.ok) throw new Error((d && (d.error || d.detail)) || `Something went wrong (HTTP ${r.status}).`);
  return d;
}
const KIND = { shop: "Shop", food: "Food", booking: "Booking", service: "Service", content: "Content", other: "Other" };
let kinds = Object.keys(KIND), current = null, loaded = false;

async function list() {
  current = null; $("#back").style.display = "none"; $("#title").textContent = "Designer";
  let d; try { d = await api("/api/designer/designs"); } catch (e) { $("#main").replaceChildren(h("p", { class: "empty" }, e.message)); return; }
  kinds = d.kinds || kinds;
  const card = (x) => h("button", { class: "dz-card", type: "button", onclick: () => open(x.id) }, h("b", {}, x.name), h("div", {}, h("span", { class: "dz-tag" }, x.platform === "android" ? "Android" : "Windows"), h("span", { class: "dz-tag" }, KIND[x.kind] || x.kind), h("span", { class: "dz-tag " + (x.ready ? "ok" : "warn") }, x.ready ? "Ready" : "Draft")), h("small", {}, `${x.pages} page${x.pages === 1 ? "" : "s"} · ${x.builtin ? "built in" : "by " + x.owner}`), x.note ? h("small", {}, x.note) : null);
  const name = h("input", { placeholder: "Name, e.g. Fresh grocery" }), plat = h("select", {}, h("option", { value: "android" }, "Android"), h("option", { value: "windows" }, "Windows")), kind = h("select", {}, kinds.map((k) => h("option", { value: k }, KIND[k] || k))), note = h("input", { placeholder: "When should the assistant use it? (optional)" });
  const make = h("div", { class: "dz-meta" }, h("div", { class: "f" }, h("label", {}, "New design"), name), h("div", { class: "f" }, h("label", {}, "Platform"), plat), h("div", { class: "f" }, h("label", {}, "Kind of app"), kind), h("div", { class: "f" }, h("label", {}, "Note"), note),
    h("button", { class: "btn primary", type: "button", onclick: async () => { try { const x = await api("/api/designer/designs", "POST", { name: name.value, platform: plat.value, kind: kind.value, note: note.value }); open(x.id); } catch (e) { toast(e.message, true); } } }, "Create design"));
  $("#main").replaceChildren(h("div", { class: "bar" }, h("h2", {}, "Designs")), h("p", { class: "help" }, "Android and Windows designs are separate. The assistant uses only designs marked Ready, and only keeps the layout and what happens on tap; it changes the name, colours, text and content for each customer."), make,
    d.designs.length ? h("div", { class: "dz-grid" }, d.designs.map(card)) : h("p", { class: "empty" }, "No designs yet. Create the first one above."));
}

async function open(id) {
  let d; try { d = await api("/api/designer/designs/" + id); } catch (e) { toast(e.message, true); return; }
  current = d; $("#back").style.display = ""; $("#title").textContent = d.name;
  const ed = h("div", { id: "ed" }), meta = h("div", { class: "dz-meta" }), probs = h("div");
  const paintMeta = () => {
    const mine = d.mine; if (d.builtin) { /* only the administrator edits the originals; anyone can duplicate one */ }
    const name = h("input", { value: d.name, disabled: !mine }), kind = h("select", { disabled: !mine }, kinds.map((k) => h("option", { value: k, selected: k === d.kind }, KIND[k] || k))), note = h("input", { value: d.note, disabled: !mine, placeholder: "When should the assistant use it?" });
    const saveMeta = async () => { try { const x = await api("/api/designer/designs/" + id, "PUT", { name: name.value, kind: kind.value, note: note.value }); Object.assign(d, x); $("#title").textContent = d.name; toast("Saved"); } catch (e) { toast(e.message, true); } };
    name.onchange = kind.onchange = note.onchange = saveMeta;
    const ready = h("button", { class: "btn " + (d.ready ? "" : "primary"), type: "button", disabled: !mine, onclick: async () => { try { const x = await api("/api/designer/designs/" + id, "PUT", { ready: !d.ready }); Object.assign(d, x); toast(d.ready ? "Ready: the assistant can use this design" : "Back to draft"); paintMeta(); } catch (e) { toast(e.message, true); } } }, d.ready ? "Take out of use" : "Mark ready");
    const dup = h("button", { class: "btn", type: "button", onclick: async () => { try { const x = await api("/api/designer/designs", "POST", { copy_from: id, name: d.name + " copy", kind: d.kind, note: d.note }); open(x.id); } catch (e) { toast(e.message, true); } } }, "Duplicate");
    const del = h("button", { class: "btn danger", type: "button", disabled: !mine || !!d.builtin, title: d.builtin ? "Built-in designs cannot be deleted" : "", onclick: async () => { if (!confirm(`Delete “${d.name}”? Apps already built from it keep their copy.`)) return; try { await api("/api/designer/designs/" + id, "DELETE"); list(); } catch (e) { toast(e.message, true); } } }, "Delete");
    meta.replaceChildren(h("div", { class: "f" }, h("label", {}, "Name"), name), h("div", { class: "f" }, h("label", {}, "Kind of app"), kind), h("div", { class: "f" }, h("label", {}, "Note for the assistant"), note), h("div", { class: "de-row" }, h("span", { class: "dz-tag" }, d.platform === "android" ? "Android" : "Windows"), h("span", { class: "dz-tag " + (d.ready ? "ok" : "warn") }, d.ready ? "Ready" : "Draft"), ready, dup, del));
    const p = d.problems || [];
    probs.replaceChildren(p.length ? h("div", { class: "dz-problems" }, h("b", {}, "Before it can be Ready:"), h("ul", {}, p.map((x) => h("li", {}, x)))) : null);
  };
  paintMeta();
  $("#main").replaceChildren(meta, probs, ed);
  const other = d.platform === "android" ? "windows" : "android";
  // The editor talks to the owner's dashboard routes; here the same calls go to this design.
  const call = async (path, opts = {}) => {
    const json = () => JSON.parse(opts.body);
    if (path === "/design") return { platforms: { [d.platform]: { exists: true, draft: d.design, pending: false }, [other]: { exists: false, draft: {}, pending: false } }, warnings: [], starter: d.design };
    if (path.startsWith("/design/ops")) { const x = await api(`/api/designer/designs/${id}/ops`, "POST", json()); Object.assign(d, x); paintMeta(); return { designs: { [d.platform]: x.design }, notes: x.notes, live: false }; }
    const x = await api(`/api/designer/designs/${id}`, "PUT", { design: json() }); Object.assign(d, x); paintMeta(); return { design: x.design, live: false };
  };
  const upload = async (file) => { const r = await fetch("/api/designer/upload", { method: "POST", credentials: "same-origin", headers: { "x-filename": encodeURIComponent(file.name) }, body: file }); const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.detail || j.error || "The upload failed."); return j.url; };
  const add = (src) => new Promise((ok, no) => { const t = document.createElement("script"); t.src = src; t.onload = ok; t.onerror = () => no(new Error("The design editor could not load.")); document.head.append(t); });
  try { if (!window.WB) await add("/design/render.js"); if (!window.DesignEditor) await add("/design/editor.js"); } catch (e) { toast(e.message, true); return; }
  DesignEditor.open(ed, { call, toast, upload, platform: d.platform, events: true, base: "/api/designer/sample", opsPath: "/design/ops", src: (c) => `/__wb/content/${c}.json`, app: "library", collections: d.schema.map((c) => c.name), schema: d.schema, changed: () => {} });
}
$("#back").onclick = list;
list();
