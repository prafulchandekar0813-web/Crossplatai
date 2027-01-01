/* The design editor inside the admin dashboard (second tab). Uses the same renderer as the app, so what the owner edits is what customers get.
   DesignEditor.open(container, { call, toast, upload, app, collections, changed }) */
(function () {
  "use strict";
  const SIZES = { android: { w: 412, h: 720 }, windows: { w: 1000, h: 620 } };
  const NAMES = { text: "Text", button: "Button", image: "Picture", video: "Video", banner: "Banner (swipe)", list: "Product list", chips: "Chips", rail: "Category rail", box: "Box", coupon: "Coupon pop-up", custom: "App part" };
  const DEFAULTS = {
    text: { w: 90, h: 40, text: "New text", style: { size: 18 } }, button: { w: 60, h: 44, label: "Button", link: "" }, image: { w: 60, h: 140 }, video: { w: 90, h: 180 },
    banner: { w: 92, h: 150, slides: [{ title: "Big offer", text: "Tell people about it", button: "Shop now", link: "" }] }, list: { w: 92, source: "/api/items", fields: { title: "name", price: "price", image: "photo" }, cols: 2, limit: 6, cardH: 200 },
    chips: { w: 100, h: 40, items: ["All", "New", "Popular"] }, rail: { w: 24, h: 260, items: ["All", "Popular", "New"] }, box: { w: 90, h: 80, style: { bg: "#e9ecef", radius: 14 } }, coupon: { w: 60, h: 50, text: "A gift for you", message: "Use this code at checkout", code: "WELCOME10", label: "Got it", delay: 3 }, custom: { w: 90, h: 60, name: "" },
  };
  const H = (tag, attrs, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) { if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else if (v === true) n.setAttribute(k, ""); else if (v !== false && v != null) n.setAttribute(k, v); }
    for (const c of kids.flat()) if (c != null && c !== false) n.append(c.nodeType ? c : document.createTextNode(String(c)));
    return n;
  };
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const slug = (t, taken) => { let b = String(t).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 24) || "page", id = b, i = 2; while (taken.includes(id)) id = b + "-" + i++; return id; };

  function open(box, api) {
    let data = null, platform = api.platform || "android", pageId = "", selId = "", timer = 0;
    const root = H("div", { class: "de" }), stage = H("div", { class: "de-stage" }), frame = H("div", { class: "de-frame" }), panel = H("div", { class: "de-panel" }), bar = H("div", { class: "de-bar" }), status = H("span", { class: "de-status" });
    stage.append(frame); root.append(bar, stage, panel); box.replaceChildren(root);
    const undo = [], redo = []; let last = "";
    const design = () => data.platforms[platform].draft;
    const pushUndo = () => { if (last) { undo.push(last); if (undo.length > 40) undo.shift(); } redo.length = 0; };
    function restore(from, to) {
      if (!from.length) return; to.push(JSON.stringify(design())); data.platforms[platform].draft = JSON.parse(from.pop()); last = JSON.stringify(design()); selId = ""; paint(); save(true);
    }
    const page = () => design().pages.find((p) => p.id === pageId) || design().pages[0];
    const sel = () => page().elements.find((e) => e.id === selId);

    async function load() {
      try { data = await api.call("/design"); } catch (e) { box.replaceChildren(H("p", { class: "empty" }, e.message)); return; }
      if (!api.platform && !data.platforms[platform].exists && data.platforms[other()].exists) platform = other();
      pageId = ""; selId = ""; paint();
    }
    const other = () => (platform === "android" ? "windows" : "android");
    function save(fromHistory) {
      if (!fromHistory) { const now = JSON.stringify(design()); if (now !== last) { pushUndo(); last = now; } }
      status.textContent = "Saving…"; clearTimeout(timer);
      timer = setTimeout(async () => {
        try { const r = await api.call(`/design/${platform}`, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(design()) }); data.platforms[platform].draft = r.design; data.platforms[platform].exists = true; status.textContent = r.live ? "Saved, live in your app" : "Saved as draft"; api.changed(); refreshWarnings(); }
        catch (e) { status.textContent = "Not saved"; api.toast(e.message, true); }
      }, 500);
    }
    function refreshWarnings() {
      const w = []; const have = (p) => data.platforms[p].exists ? data.platforms[p].draft.pages : null; const a = have("android"), b = have("windows");
      if (a && b) { for (const [x, y, xn, yn] of [[a, b, "Android", "Windows"], [b, a, "Windows", "Android"]]) for (const p of x) if (!y.find((q) => q.id === p.id)) w.push({ page: p, from: xn.toLowerCase(), text: `The page “${p.title}” exists on ${xn} but not on ${yn}. ${yn} users will not see it.` }); }
      data.warns = w;
    }
    function paint() {
      refreshWarnings();
      const cur = data.platforms[platform];
      bar.replaceChildren(
        api.platform ? H("b", {}, platform === "android" ? "Android design" : "Windows design") : H("div", { class: "de-seg" }, ["android", "windows"].map((p) => H("button", { "aria-current": String(p === platform), onclick: () => { platform = p; pageId = ""; selId = ""; last = ""; undo.length = 0; redo.length = 0; paint(); } }, p === "android" ? "Android" : "Windows"))),
        H("button", { class: "btn", disabled: !undo.length, onclick: () => restore(undo, redo) }, "↶ Undo"), H("button", { class: "btn", disabled: !redo.length, onclick: () => restore(redo, undo) }, "↷ Redo"),
        status);
      if (!cur.exists) { frame.replaceChildren(); panel.replaceChildren(missingPanel()); stage.style.height = "0"; return; }
      stage.style.height = ""; const d = design(); if (!pageId) pageId = d.pages[0].id; if (!last) last = JSON.stringify(d);
      bar.append(H("div", { class: "de-row" },
        H("select", { "aria-label": "Page", onchange: (e) => { pageId = e.target.value; selId = ""; paint(); } }, d.pages.map((p) => H("option", { value: p.id, selected: p.id === pageId }, p.title + (p.tab ? "  ▪ tab" : "")))),
        H("button", { class: "btn", onclick: addPage }, "+ Page"), H("button", { class: "btn", onclick: () => { selId = ""; showPanel("page"); } }, "Page"), H("button", { class: "btn", onclick: () => { selId = ""; showPanel("theme"); } }, "Theme")));
      for (const w of data.warns) bar.append(H("div", { class: "note" }, H("span", {}, w.text), H("button", { class: "btn", onclick: () => copyPage(w) }, `Add to ${w.from === "android" ? "Windows" : "Android"}`)));
      redraw(); showPanel();
    }
    function missingPanel() {
      const o = data.platforms[other()];
      return H("div", { class: "empty" }, H("p", {}, `There is no ${platform === "android" ? "Android" : "Windows"} design yet.`),
        H("div", { class: "de-row" }, H("button", { class: "btn primary", onclick: () => { data.platforms[platform] = { exists: true, draft: clone(data.starter), pending: true }; paint(); save(); } }, "Start a blank design"),
          o.exists ? H("button", { class: "btn", onclick: () => { data.platforms[platform] = { exists: true, draft: clone(o.draft), pending: true }; paint(); save(); } }, `Copy the ${other() === "android" ? "Android" : "Windows"} design`) : null));
    }
    function addPage() {
      const title = (prompt("Name of the new page") || "").trim(); if (!title) return;
      const id = slug(title, design().pages.map((p) => p.id)); design().pages.push({ id, title, icon: "•", tab: false, top: { show: true, title, back: true }, elements: [] }); pageId = id; selId = ""; paint(); save();
    }
    function copyPage(w) {
      const target = w.from === "android" ? "windows" : "android", t = data.platforms[target];
      if (!t.exists) t.draft = clone(data.starter), t.exists = true;
      t.draft.pages.push(clone(w.page)); const keep = platform; platform = target; save(); platform = keep; api.toast(`Added to ${target === "android" ? "Android" : "Windows"}. Open that tab to adjust it.`); paint();
    }
    function redraw() {
      const sz = SIZES[platform], d = design(); frame.style.width = sz.w + "px"; frame.style.height = sz.h + "px";
      const fit = () => { const k = Math.min(1, (stage.clientWidth || sz.w) / sz.w); frame.style.transform = `scale(${k})`; stage.style.height = Math.round(sz.h * k) + 4 + "px"; frame._k = k; };
      fit();
      const r = WB.render(frame, d, pageId, { app: api.app, platform, base: api.base != null ? api.base : "/live/" + api.app, edit: true, go: (id) => { if (d.pages.some((p) => p.id === id)) { pageId = id; selId = ""; paint(); } } });
      frame._ctx = r.ctx;
      for (const n of r.ctx.canvas.querySelectorAll("[data-eid]")) n.addEventListener("click", (ev) => { ev.stopPropagation(); selId = n.dataset.eid; redraw(); showPanel(); });
      r.ctx.canvas.addEventListener("click", () => { if (selId) { selId = ""; redraw(); showPanel(); } });
      r.done.then(() => overlay());
      overlay();
    }
    function overlay() {
      const ctx = frame._ctx; if (!ctx) return; ctx.canvas.querySelectorAll(".de-sel, .de-guide").forEach((n) => n.remove());
      const e = sel(); if (!e) return;
      const node = ctx.canvas.querySelector(`[data-eid="${e.id}"]`), o = H("div", { class: "de-sel" }, H("i", { class: "de-grip", "aria-label": "Resize" }));
      o.style.cssText = `left:${e.x}%;top:${e.y}px;width:${e.w}%;height:${node ? node.offsetHeight : e.h}px`;
      o.addEventListener("pointerdown", (ev) => startDrag(ev, e, o, ev.target.classList.contains("de-grip")));
      ctx.canvas.append(o);
    }
    function startDrag(ev, e, o, resize) {
      ev.preventDefault(); ev.stopPropagation(); o.setPointerCapture(ev.pointerId);
      const k = frame._k || 1, cw = frame._ctx.canvas.offsetWidth, sx = ev.clientX, sy = ev.clientY, ox = e.x, oy = e.y, ow = e.w, oh = e.h;
      const guide = H("div", { class: "de-guide" }); frame._ctx.canvas.append(guide);
      const move = (m) => {
        const dx = (m.clientX - sx) / k / cw * 100, dy = (m.clientY - sy) / k;
        if (resize) { if (e.type !== "list") { e.w = Math.max(4, Math.min(100 - e.x, Math.round((ow + dx) * 2) / 2)); e.h = Math.max(16, Math.round(oh + dy)); } }
        else {
          let nx = Math.round((ox + dx) * 2) / 2, c = nx + e.w / 2, snapped = false;
          for (const t of [50 - e.w / 2, 0, 100 - e.w, 5, 95 - e.w]) if (Math.abs(nx - t) < 1.5) { nx = t; snapped = t === 50 - e.w / 2; }
          e.x = Math.max(0, Math.min(100 - e.w, nx)); e.y = Math.max(0, Math.round(oy + dy)); guide.style.display = snapped ? "block" : "none"; void c;
        }
        o.style.left = e.x + "%"; o.style.top = e.y + "px"; o.style.width = e.w + "%"; o.style.height = e.h + "px";
        const n = frame._ctx.canvas.querySelector(`[data-eid="${e.id}"]`); if (n) { n.style.left = o.style.left; n.style.top = o.style.top; n.style.width = o.style.width; n.style.height = o.style.height; }
      };
      const up = () => { o.removeEventListener("pointermove", move); o.removeEventListener("pointerup", up); o.removeEventListener("pointercancel", up); guide.remove(); save(); showPanel(); };
      o.addEventListener("pointermove", move); o.addEventListener("pointerup", up); o.addEventListener("pointercancel", up);
    }

    // ---------- panels ----------
    const field = (label, control, help) => H("div", { class: "f" }, H("label", {}, label), control, help ? H("div", { class: "help" }, help) : null);
    const input = (obj, key, opts = {}) => { const el = H(opts.long ? "textarea" : "input", { type: opts.type || "text", value: obj[key] ?? "", step: opts.step, placeholder: opts.ph, list: opts.list, oninput: (ev) => { const v = ev.target.value; obj[key] = opts.num ? (v === "" ? 0 : Number(v)) : v; opts.live ? live() : commit(opts.skip); } }); if (opts.long) el.value = obj[key] ?? ""; return el; };
    const color = (obj, key) => { const v = obj[key] || ""; return H("div", { class: "de-row" }, H("input", { type: "color", value: /^#[0-9a-f]{6}$/i.test(v) ? v : "#ffffff", oninput: (ev) => { obj[key] = ev.target.value; commit(true); } }), H("button", { class: "btn", type: "button", onclick: () => { delete obj[key]; commit(); showPanel(); } }, "Default")); };
    const select = (obj, key, opts, after) => H("select", { onchange: (ev) => { obj[key] = ev.target.value; (after || commit)(); } }, opts.map(([v, t]) => H("option", { value: v, selected: String(obj[key] ?? "") === String(v) }, t)));
    function commit(skipPanel) { redraw(); save(); if (!skipPanel) { /* keep focus in inputs: the panel is not rebuilt */ } }
    function live() { redraw(); save(); }
    function linkControl(obj, key) {
      const v = obj[key] || "", kind = v.startsWith("page:") ? "page" : v.startsWith("app:") ? "app" : v.startsWith("tel:") ? "tel" : /^https?:/.test(v) ? "url" : "";
      const val = H("div", {}), setv = (x) => { obj[key] = x; commit(true); };
      const draw = (k) => {
        val.replaceChildren();
        if (k === "page") val.append(H("select", { onchange: (ev) => setv("page:" + ev.target.value) }, design().pages.map((p) => H("option", { value: p.id, selected: v === "page:" + p.id }, p.title))));
        else if (k) val.append(H("input", { value: v.replace(/^(page:|app:|tel:)/, ""), placeholder: { app: "action name, e.g. checkout", tel: "+91 98765 43210", url: "https://" }[k], oninput: (ev) => setv((k === "url" ? "" : k + ":") + ev.target.value.trim()) }));
      };
      const kindSel = H("select", { onchange: (ev) => { const k = ev.target.value; if (!k) setv(""); else if (k === "page") setv("page:" + design().pages[0].id); else setv(k === "url" ? "https://" : k + ":"); draw(k); } },
        [["", "Does nothing"], ["page", "Opens a page"], ["url", "Opens a web address"], ["tel", "Calls a number"], ["app", "Runs an app action"]].map(([a, b]) => H("option", { value: a, selected: a === kind }, b)));
      draw(kind); return H("div", { class: "de-col" }, kindSel, val);
    }
    function mediaControl(obj, key, kind) {
      const pick = H("input", { type: "file", accept: kind === "video" ? "video/*" : "image/*", style: "display:none", onchange: async () => { const f = pick.files[0]; if (!f) return; try { obj[key] = await api.upload(f); commit(); showPanel(); api.toast("Uploaded"); } catch (e) { api.toast(e.message, true); } pick.value = ""; } });
      return H("div", { class: "de-col" }, H("div", { class: "de-row" }, H("button", { class: "btn", type: "button", onclick: () => pick.click() }, kind === "video" ? "Upload video" : "Upload picture"), H("button", { class: "btn", type: "button", onclick: () => { obj[key] = ""; commit(); showPanel(); } }, "Remove")), input(obj, key, { ph: "Or paste a web address" }), pick);
    }
    const styleFields = (e, keys) => keys.map((k) => ({
      bg: () => field("Background", color(e.style, "bg")), color: () => field("Text colour", color(e.style, "color")), radius: () => field("Roundness", input(e.style, "radius", { type: "number", num: true })),
      size: () => field("Text size", input(e.style, "size", { type: "number", num: true })), weight: () => field("Boldness", select(e.style, "weight", [["", "Normal"], [600, "Semi-bold"], [700, "Bold"], [800, "Extra bold"]], () => { e.style.weight = Number(e.style.weight) || undefined; commit(); })),
      bg2: () => field("Gradient: second colour", color(e.style, "bg2")), border: () => field("Outline colour", color(e.style, "border")),
      shadow: () => field("Shadow", select(e.style, "shadow", [[0, "None"], [1, "Soft"], [2, "Medium"], [3, "Strong"]], () => { e.style.shadow = Number(e.style.shadow) || 0; commit(); })),
      align: () => field("Alignment", select(e.style, "align", [["", "Default"], ["left", "Left"], ["center", "Centre"], ["right", "Right"]])), opacity: () => field("Opacity (0.1 to 1)", input(e.style, "opacity", { type: "number", num: true, step: "0.1" })),
    }[k]()));
    function slidesEditor(e) {
      return H("div", { class: "de-col" }, e.slides.map((s, i) => H("div", { class: "de-card" }, H("b", {}, "Slide " + (i + 1)),
        field("Title", input(s, "title")), field("Text", input(s, "text")), field("Button text", input(s, "button")), field("Button link", linkControl(s, "link")), field("Picture", mediaControl(s, "src", "image")), field("Background", color(s, "bg")),
        e.slides.length > 1 ? H("button", { class: "btn danger", type: "button", onclick: () => { e.slides.splice(i, 1); commit(); showPanel(); } }, "Remove slide") : null)),
        e.slides.length < 12 ? H("button", { class: "btn", type: "button", onclick: () => { e.slides.push({ title: "New slide", text: "", button: "", link: "" }); commit(); showPanel(); } }, "+ Add a slide") : null);
    }
    // ---------- events: what happens on a trigger (a fixed list of steps, designs.py ACTIONS) ----------
    const ACT = { go: "Go to page", back: "Go back", popup: "Show a pop-up", link: "Open a link or call", filter: "Filter the lists", show: "Show an element", hide: "Hide an element", toggle: "Show or hide an element", scroll: "Scroll to an element", toast: "Show a short message", call: "Run app code", set: "Remember a value", if: "If a value is…" };
    const NEWACT = { go: () => ({ act: "go", page: design().pages[0].id }), back: () => ({ act: "back" }), popup: () => ({ act: "popup", title: "Hello", text: "", code: "", button: "OK" }), link: () => ({ act: "link", url: "https://" }), filter: () => ({ act: "filter", value: "" }),
      show: () => ({ act: "show", target: "" }), hide: () => ({ act: "hide", target: "" }), toggle: () => ({ act: "toggle", target: "" }), scroll: () => ({ act: "scroll", target: "" }), toast: () => ({ act: "toast", text: "Done" }), call: () => ({ act: "call", handler: "" }),
      set: () => ({ act: "set", var: "choice", value: "yes" }), if: () => ({ act: "if", var: "choice", equals: "yes", then: [], else: [] }) };
    function stepsEditor(list, depth) {
      const box = H("div", { class: "de-col" });
      const targets = page().elements.map((x) => [x.id, NAMES[x.type] + " (" + x.id + ")"]);
      list.forEach((a, i) => {
        const row = H("div", { class: "de-card" }, H("div", { class: "de-row" }, H("b", {}, ACT[a.act] || a.act), H("button", { class: "btn", type: "button", onclick: () => { list.splice(i, 1); commit(); showPanel(); } }, "Remove")));
        if (a.act === "go") row.append(H("select", { onchange: (x) => { a.page = x.target.value; commit(true); } }, design().pages.map((p) => H("option", { value: p.id, selected: a.page === p.id }, p.title))));
        if (a.act === "popup") row.append(input(a, "title", { ph: "Heading", live: true }), input(a, "text", { ph: "Message", live: true }), input(a, "code", { ph: "Code (optional)", live: true }), input(a, "button", { ph: "Button text", live: true }));
        if (a.act === "link") row.append(input(a, "url", { ph: "https://… or tel:+91…", live: true }));
        if (a.act === "filter") row.append(input(a, "value", { ph: "Value to show, e.g. Dairy (empty shows all)", live: true }));
        if (["show", "hide", "toggle", "scroll"].includes(a.act)) row.append(H("select", { onchange: (x) => { a.target = x.target.value; commit(true); } }, [["", "Choose an element"], ...targets].map(([v, t]) => H("option", { value: v, selected: a.target === v }, t))));
        if (a.act === "toast") row.append(input(a, "text", { live: true }));
        if (a.act === "call") row.append(input(a, "handler", { ph: "name of the app's code, e.g. checkout", live: true }));
        if (a.act === "set") row.append(input(a, "var", { ph: "name", live: true }), input(a, "value", { ph: "value", live: true }));
        if (a.act === "if") { row.append(input(a, "var", { ph: "remembered value name", live: true }), input(a, "equals", { ph: "is equal to", live: true }), H("b", {}, "Then"), stepsEditor(a.then, depth + 1), H("b", {}, "Otherwise"), stepsEditor(a.else, depth + 1)); }
        box.append(row);
      });
      const add = H("select", { onchange: (x) => { const k = x.target.value; if (k) { list.push(NEWACT[k]()); commit(); showPanel(); } } }, [["", "+ Add a step"], ...Object.entries(ACT).filter(([k]) => k !== "if" || depth < 1)].map(([v, t]) => H("option", { value: v }, t)));
      box.append(add); return box;
    }
    function eventsEditor(owner, triggers) {
      owner.events = owner.events || [];
      const NAME = { tap: "When tapped", open: "When the page opens", timer: "After a few seconds" };
      const box = H("div", { class: "de-col" }, H("h3", {}, "What happens"), H("p", { class: "help" }, "Pick a trigger, then add steps. Steps run in order."));
      owner.events.forEach((v, i) => {
        const head = H("div", { class: "de-row" }, triggers.length > 1 ? select(v, "on", triggers.map((t) => [t, NAME[t]]), () => { if (v.on === "timer" && v.after == null) v.after = 5; commit(); showPanel(); }) : H("b", {}, NAME[v.on]),
          v.on === "timer" ? H("span", {}, input(v, "after", { type: "number", num: true, live: true }), " seconds") : null, H("button", { class: "btn", type: "button", onclick: () => { owner.events.splice(i, 1); commit(); showPanel(); } }, "Remove"));
        box.append(H("div", { class: "de-card" }, head, stepsEditor(v.do, 0)));
      });
      box.append(H("button", { class: "btn", type: "button", onclick: () => { owner.events.push({ on: triggers[0], do: [{ act: "toast", text: "Hello" }] }); commit(); showPanel(); } }, "+ Add what happens"));
      return box;
    }
    function elementPanel(e) {
      const rows = [];
      if (e.type === "text") rows.push(field("Text", input(e, "text", { long: true, live: true })), ...styleFields(e, ["size", "weight", "align", "color", "bg", "bg2", "radius", "border", "shadow"]));
      if (e.type === "button") rows.push(field("Button text", input(e, "label", { live: true })), field("When tapped", linkControl(e, "link")), ...styleFields(e, ["bg", "bg2", "color", "radius", "size", "border", "shadow"]));
      if (e.type === "image") rows.push(field("Picture", mediaControl(e, "src", "image")), field("When tapped", linkControl(e, "link")), ...styleFields(e, ["radius", "border", "shadow"]));
      if (e.type === "video") rows.push(field("Video", mediaControl(e, "src", "video")), ...styleFields(e, ["radius"]));
      if (e.type === "box") rows.push(...styleFields(e, ["bg", "bg2", "radius", "opacity", "border", "shadow"]));
      if (e.type === "chips" || e.type === "rail") rows.push(field(e.type === "rail" ? "Categories (one per line)" : "Chips (one per line)", H("textarea", { oninput: (ev) => { e.items = ev.target.value.split("\n").map((x) => x.trim()).filter(Boolean).slice(0, 30); commit(true); } }, (e.items || []).join("\n"))), ...styleFields(e, ["bg", "color"]), H("p", { class: "help" }, "Tapping one filters the product lists on this page that have a filter field. A name like All shows everything."));
      if (e.type === "banner") rows.push(slidesEditor(e), ...styleFields(e, ["radius"]));
      if (e.type === "list") rows.push(
        field("Where the items come from", input(e, "source", { list: "de-src", live: true }), "The app's public list, e.g. /api/dishes. Products added in Edit app appear here by themselves."),
        H("datalist", { id: "de-src" }, (api.collections || []).map((c) => H("option", { value: api.src ? api.src(c) : "/api/" + c }))),
        field("Card title field", input(e.fields, "title", { live: true })), field("Card sub-line field", input(e.fields, "sub", { live: true })), field("Price field", input(e.fields, "price", { live: true })), field("Picture field", input(e.fields, "image", { live: true })),
        field("Add to cart button", select(e, "add", [[false, "Hidden"], [true, "Shown on every card"]], () => { e.add = String(e.add) === "true"; commit(); })), field("Filter by field (optional)", input(e, "filter", { live: true }), "A field of the list, for example category. Chips and the rail on this page then filter it."), field("Columns (1 to 4)", input(e, "cols", { type: "number", num: true, live: true })), field("How many cards to show", input(e, "limit", { type: "number", num: true, live: true })), field("Card height", input(e, "cardH", { type: "number", num: true, live: true })), ...styleFields(e, ["radius"]));
      if (e.type === "coupon") rows.push(field("Heading", input(e, "text")), field("Message", input(e, "message")), field("Coupon code", input(e, "code")), field("Close button text", input(e, "label")), field("Appears after (seconds)", input(e, "delay", { type: "number", num: true })), H("p", { class: "help" }, "Shown once to each visitor."));
      if (e.type === "custom") rows.push(field("App part name", input(e, "name"), "Built by the assistant inside the app, for example cart."));
      const nudge = (dx, dy) => () => { e.x = Math.max(0, Math.min(100 - e.w, Math.round((e.x + dx) * 2) / 2)); e.y = Math.max(0, e.y + dy); commit(); showPanel(); };
      const size = (dw, dh) => () => { e.w = Math.max(4, Math.min(100 - e.x, e.w + dw)); if (e.type !== "list") e.h = Math.max(16, e.h + dh); commit(); showPanel(); };
      return H("div", { class: "de-col" }, H("h3", {}, NAMES[e.type]),
        H("div", { class: "de-pad" }, H("span", {}), H("button", { class: "btn", onclick: nudge(0, -8), "aria-label": "Up" }, "↑"), H("span", {}), H("button", { class: "btn", onclick: nudge(-1, 0), "aria-label": "Left" }, "←"), H("span", { class: "de-mute" }, "Move"), H("button", { class: "btn", onclick: nudge(1, 0), "aria-label": "Right" }, "→"), H("span", {}), H("button", { class: "btn", onclick: nudge(0, 8), "aria-label": "Down" }, "↓"), H("span", {})),
        H("div", { class: "de-row" }, H("button", { class: "btn", onclick: size(-4, -8) }, "Smaller"), H("button", { class: "btn", onclick: size(4, 8) }, "Bigger"), H("button", { class: "btn", onclick: () => { e.z = Math.min(50, (e.z || 1) + 1); commit(); showPanel(); } }, "Front"), H("button", { class: "btn", onclick: () => { e.z = Math.max(0, (e.z || 1) - 1); commit(); showPanel(); } }, "Back")),
        ...rows,
        api.events ? H("label", { class: "de-check" }, H("input", { type: "checkbox", checked: !!e.hidden, onchange: (ev) => { e.hidden = ev.target.checked; commit(true); } }), " Starts hidden (a step shows it later)") : null,
        api.events ? eventsEditor(e, ["tap"]) : null,
        H("div", { class: "de-row" }, H("button", { class: "btn", onclick: () => { const c = clone(e); c.id = slug(e.type, page().elements.map((x) => x.id)); c.y += 20; page().elements.push(c); selId = c.id; paint(); save(); } }, "Duplicate"), H("button", { class: "btn danger", onclick: () => { page().elements = page().elements.filter((x) => x.id !== e.id); selId = ""; paint(); save(); } }, "Delete")));
    }
    const TPL = { hero: "Hero banner", banners: "Swipe banners", chips: "Filter chips", heading: "Heading", text: "Text block", grid: "Product grid", categories: "Category tiles", rail_grid: "Category rail + products", cart: "Cart and checkout", button: "Button", image: "Picture", video: "Video", cta: "Call to action", info: "Contact info", coupon: "Coupon pop-up", spacer: "Space" };
    function tplParams(t) {
      const cols = api.schema || [], c = cols.find((x) => x.fields.some((f) => f.type === "select")) || cols[0], sel = c && c.fields.find((f) => f.type === "select");
      const p = { hero: { title: "Your big headline", text: "A short line that sells", button: "Shop now" }, banners: { slides: [{ title: "Offer one", bg: "#e8590c" }, { title: "Offer two", bg: "#2b8a3e" }, { title: "Offer three", bg: "#1971c2" }] },
        chips: c && sel ? { collection: c.name, by: sel.key } : { items: ["All", "New", "Popular"] }, heading: { text: "A heading" }, text: { text: "Write something here." },
        grid: c ? { collection: c.name } : null, categories: c ? { collection: c.name } : null, cart: {}, rail_grid: c ? (sel ? { collection: c.name, by: sel.key } : { collection: c.name, items: ["All", "Popular", "New"] }) : null,
        button: { label: "Button" }, image: {}, video: {}, cta: { title: "Get 10% off your first order", button: "Order now" }, info: { lines: ["Open every day, 9 am to 9 pm", "Your address here"], phone: "" }, coupon: { title: "A gift for you", message: "Use this code at checkout", code: "WELCOME10" }, spacer: {} }[t];
      return p;
    }
    async function addSection(t) {
      const params = tplParams(t);
      if (params === null) { api.toast("Add a list in Edit app first (for example your products); this section shows a list.", true); return; }
      try {
        const r = await api.call(api.opsPath || "/design/ops", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ ops: [{ op: "add_section", page: pageId, platform, template: t, ...params }] }) });
        pushUndo(); data.platforms[platform].draft = r.designs[platform]; data.platforms[platform].exists = true; last = JSON.stringify(design()); selId = ""; paint(); status.textContent = r.live ? "Saved, live in your app" : "Saved as draft"; api.changed();
      } catch (e) { api.toast(e.message, true); }
    }
    function addMenu() {
      return H("div", { class: "de-col" }, H("h3", {}, "Add a section"), H("p", { class: "help" }, "Sections stack under the content already on the page and fit this screen. Then tap anything in the preview to change it."),
        H("div", { class: "de-add" }, Object.keys(TPL).map((t) => H("button", { class: "btn", onclick: () => addSection(t) }, "+ " + TPL[t]))),
        H("h3", {}, "Or add one element"), H("div", { class: "de-add" }, Object.keys(NAMES).filter((t) => t !== "custom").map((t) => H("button", { class: "btn", onclick: () => {
          const e = Object.assign({ id: slug(t, page().elements.map((x) => x.id)), type: t, x: 4, y: 0, w: 90, h: 48, z: 1, style: {} }, clone(DEFAULTS[t]));
          e.x = Math.round((100 - e.w) / 2 * 2) / 2; e.y = page().elements.length ? Math.max(...page().elements.map((x) => x.y + x.h)) + 14 : 12; page().elements.push(e); selId = e.id; paint(); save(); setTimeout(() => stage.scrollIntoView({ block: "nearest" }), 0);
        } }, "+ " + NAMES[t]))), H("p", { class: "help" }, "Tap an element in the preview to select it. Then drag it, or use the arrows. The corner handle resizes."));
    }
    function pagePanel() {
      const p = page(), d = design();
      return H("div", { class: "de-col" }, H("h3", {}, "This page"), field("Page name", input(p, "title", { live: true })), field("Top bar title", input(p.top, "title", { live: true })),
        H("div", { class: "de-row" }, H("label", { class: "de-check" }, H("input", { type: "checkbox", checked: p.top.show !== false, onchange: (ev) => { p.top.show = ev.target.checked; commit(); } }), " Top bar"), H("label", { class: "de-check" }, H("input", { type: "checkbox", checked: !!p.tab, onchange: (ev) => { p.tab = ev.target.checked; commit(); paint(); } }), " Show in the bottom tabs (sidebar on Windows)"), H("label", { class: "de-check" }, H("input", { type: "checkbox", checked: !!p.top.back, onchange: (ev) => { p.top.back = ev.target.checked; commit(); } }), " Back arrow")),
        field("Tab icon (an emoji)", input(p, "icon", { live: true })), field("Top bar colour", color(p.top, "bg")),
        api.events ? eventsEditor(p, ["open", "timer"]) : null,
        d.pages.length > 1 ? H("button", { class: "btn danger", onclick: () => { if (!confirm(`Delete the page “${p.title}” and everything on it?`)) return; d.pages = d.pages.filter((x) => x.id !== p.id); pageId = ""; selId = ""; paint(); save(); } }, "Delete this page") : null);
    }
    function themePanel() {
      const t = design().theme;
      return H("div", { class: "de-col" }, H("h3", {}, "Colours and style for the whole app"), field("Main colour", color(t, "brand")), field("Page background", color(t, "bg")), field("Text colour", color(t, "text")), field("Card colour", color(t, "card")),
        field("Roundness", input(t, "radius", { type: "number", num: true })), field("Font", select(t, "font", [["system", "Clean"], ["rounded", "Friendly"], ["serif", "Classic"], ["mono", "Technical"]])));
    }
    let panelKind = "";
    function showPanel(kind) {
      if (kind) panelKind = kind; else if (!selId) panelKind = "";
      const e = sel(); panel.replaceChildren(e ? elementPanel(e) : panelKind === "page" ? pagePanel() : panelKind === "theme" ? themePanel() : addMenu());
    }
    addEventListener("resize", () => { if (frame._ctx && data && data.platforms[platform].exists) { const k = Math.min(1, (stage.clientWidth || SIZES[platform].w) / SIZES[platform].w); frame.style.transform = `scale(${k})`; frame._k = k; stage.style.height = Math.round(SIZES[platform].h * k) + 4 + "px"; } });
    load();
  }
  window.DesignEditor = { open };
})();
