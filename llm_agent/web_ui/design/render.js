/* The shared renderer: draws an app's screens from its design (designs.py). Used by the app itself and by the editor in the admin dashboard.
   In the app (index.html at the app's root):  <div id="wb-app"></div><script src="__wb/render.js"></script>   (the platform serves __wb/ at the app's own address)
   App behaviour stays in the app: WB.handlers.checkout = () => ...  (a button with link "app:checkout" calls it)
                                   WB.components.cart = (el, props, ctx) => ...  (an element of type "custom" with name "cart")
                                   WB.handlers.open = (item) => ...  (a list card was tapped)   WB.handlers.chip = (label) => ...  */
(function () {
  "use strict";
  const WB = window.WB = window.WB || { handlers: {}, components: {} };
  const script = document.currentScript;
  const KIT = script && script.src ? script.src.replace(/render\.js(\?.*)?$/, "") : "/design/";          // the app's own  __wb/  folder, or the platform's /design/ in the editor
  const CSS = `.wb{--brand:#3b5bdb;--bg:#f5f6f8;--text:#15181d;--card:#fff;--r:14px;--tint:color-mix(in srgb,var(--brand) 12%,transparent);--line:color-mix(in srgb,var(--text) 10%,transparent);position:relative;display:flex;flex-direction:column;height:100vh;height:100dvh;background:var(--bg);color:var(--text);font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;overflow:hidden;box-sizing:border-box;margin:0 auto;-webkit-font-smoothing:antialiased;-webkit-tap-highlight-color:transparent}
.wb.edit{height:auto;min-height:0}
.wb *{box-sizing:border-box}.wb.serif{font-family:Georgia,serif}.wb.rounded{font-family:"Nunito","Trebuchet MS",system-ui,sans-serif}.wb.mono{font-family:ui-monospace,Menlo,monospace}
.wb.android{max-width:480px}.wb.windows{max-width:1400px;flex-direction:row}.wb-main{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}
.wb-top{display:flex;align-items:center;gap:10px;padding:14px 18px;padding-top:calc(14px + env(safe-area-inset-top,0px));background:color-mix(in srgb,var(--card) 88%,transparent);-webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px);border-bottom:1px solid var(--line);font-weight:800;font-size:18px;letter-spacing:-.01em;flex:none;z-index:3}.wb-top button{border:0;background:none;font-size:24px;line-height:1;color:inherit;cursor:pointer;padding:4px 8px;margin-left:-8px}
.wb-scroll{flex:1;overflow-y:auto;overflow-x:hidden;position:relative;-webkit-overflow-scrolling:touch;overscroll-behavior:contain;scroll-behavior:smooth}.wb-canvas{position:relative;width:100%}
@media(prefers-reduced-motion:no-preference){.wb:not(.edit) .wb-canvas{animation:wbin .32s ease both}@keyframes wbin{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}}
.wb-el{position:absolute;overflow:hidden}.wb-el img,.wb-el video{width:100%;height:100%;object-fit:cover;display:block}
.wb-text{white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.4;letter-spacing:-.005em}.wb-btn{display:flex;align-items:center;justify-content:center;border:0;font:inherit;font-weight:700;cursor:pointer;background:var(--brand);color:#fff;padding:0 18px;text-align:center;min-height:44px;box-shadow:0 4px 14px color-mix(in srgb,var(--brand) 38%,transparent);transition:transform .12s,box-shadow .12s,filter .12s}.wb-btn:active{transform:scale(.97);filter:brightness(.94)}
.wb-chips{display:flex;gap:8px;overflow-x:auto;align-items:center;scrollbar-width:none;padding:2px 2px}.wb-chip{flex:none;border:1px solid var(--line);background:var(--card);border-radius:99px;padding:8px 16px;font:inherit;font-size:14px;font-weight:600;cursor:pointer;color:inherit;transition:background .15s,color .15s,transform .12s;min-height:38px}.wb-chip:active{transform:scale(.96)}
.wb-rail{display:flex;flex-direction:column;gap:8px;height:100%;overflow-y:auto;scrollbar-width:none;padding:2px}.wb-rail .wb-chip{border-radius:var(--r);text-align:center;padding:10px 6px;font-size:13px}.wb-chip.on{background:var(--brand);color:#fff;border-color:var(--brand);box-shadow:0 4px 12px color-mix(in srgb,var(--brand) 35%,transparent)}
.wb-slides{display:flex;height:100%;overflow-x:auto;scroll-snap-type:x mandatory;scrollbar-width:none}.wb-slide{flex:0 0 94%;margin-right:10px;scroll-snap-align:start;position:relative;border-radius:var(--r);overflow:hidden;background:linear-gradient(135deg,var(--brand),color-mix(in srgb,var(--brand) 62%,#000));color:#fff;display:flex;flex-direction:column;justify-content:center;gap:8px;padding:20px 22px}
.wb-slide::before{content:"";position:absolute;right:-40px;top:-50px;width:190px;height:190px;border-radius:50%;background:rgba(255,255,255,.14);z-index:0}.wb-slide::after{content:"";position:absolute;right:50px;bottom:-70px;width:150px;height:150px;border-radius:50%;background:rgba(255,255,255,.09);z-index:0}
.wb-slide:only-child{flex-basis:100%;margin:0}.wb-slide img{position:absolute;inset:0;z-index:0}.wb-slide img~*{position:relative}.wb-slide>*:not(img){position:relative;z-index:1}.wb-slide img+*::before{z-index:0}.wb-slide b{font-size:24px;line-height:1.15;font-weight:800;letter-spacing:-.02em;text-shadow:0 1px 8px rgba(0,0,0,.18)}.wb-slide span{opacity:.92;font-size:15px}.wb-slide .wb-btn{align-self:flex-start;height:40px;min-height:40px;border-radius:99px;background:#fff;color:#111;font-size:14px;box-shadow:0 4px 14px rgba(0,0,0,.2);margin-top:4px}
.wb-grid{display:grid;gap:12px;align-content:start}.wb-card{background:var(--card);border-radius:var(--r);overflow:hidden;display:flex;flex-direction:column;cursor:pointer;box-shadow:0 2px 12px rgba(20,24,40,.07);border:1px solid var(--line);transition:transform .15s,box-shadow .15s;position:relative}.wb-card:active{transform:scale(.985)}@media(hover:hover){.wb-card:hover{transform:translateY(-2px);box-shadow:0 8px 24px rgba(20,24,40,.12)}}
.wb-card .pic{flex:1;min-height:0;background:var(--tint);display:grid;place-items:center;overflow:hidden}.wb-card .pic img{width:100%;height:100%;object-fit:cover}.wb-card .pic.ph{background:linear-gradient(135deg,var(--brand),color-mix(in srgb,var(--brand) 55%,#000));color:#fff;font-size:34px;font-weight:800}.wb-card .t{padding:10px 12px 12px;display:grid;gap:2px;position:relative}.wb-card b{font-size:15px;line-height:1.25;letter-spacing:-.01em}.wb-card small{opacity:.62;font-size:13px}.wb-card .p{font-weight:800;color:var(--brand);font-size:15px}
.wb-grid.row .wb-card{flex-direction:row}.wb-grid.row .pic{flex:0 0 34%}.wb-grid.row .t{flex:1;align-content:center;padding-right:54px;min-width:0}.wb-grid.row .pic.ph{font-size:28px}
.wb-add{position:absolute;right:10px;bottom:10px;width:36px;height:36px;border-radius:50%;border:0;background:var(--brand);color:#fff;font-size:22px;line-height:1;cursor:pointer;display:grid;place-items:center;box-shadow:0 4px 12px color-mix(in srgb,var(--brand) 40%,transparent);transition:transform .12s}.wb-add:active{transform:scale(.88)}
.wb-sk{border-radius:var(--r);background:linear-gradient(100deg,var(--tint) 30%,color-mix(in srgb,var(--brand) 5%,transparent) 50%,var(--tint) 70%);background-size:200% 100%;animation:wbsk 1.2s linear infinite}@keyframes wbsk{to{background-position:-200% 0}}@media(prefers-reduced-motion:reduce){.wb-sk{animation:none}}
.wb-tabs{display:flex;background:color-mix(in srgb,var(--card) 92%,transparent);-webkit-backdrop-filter:saturate(1.4) blur(14px);backdrop-filter:saturate(1.4) blur(14px);border-top:1px solid var(--line);flex:none;z-index:3;padding:6px 6px calc(6px + env(safe-area-inset-bottom,0px))}.wb-tabs button{flex:1;border:0;background:none;padding:2px 2px;font:inherit;font-size:11.5px;font-weight:600;color:inherit;opacity:.58;cursor:pointer;display:grid;gap:1px;justify-items:center;min-width:0;position:relative}.wb-tabs button span{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.wb-tabs button i{font-style:normal;font-size:20px;line-height:1;padding:5px 18px;border-radius:99px;transition:background .2s}.wb-tabs button.on{opacity:1;color:var(--brand);font-weight:800}.wb-tabs button.on i{background:var(--tint)}
.wb-top .wb-title{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.wb-logo{height:28px;width:auto;max-width:90px;object-fit:contain;border-radius:6px}.wb-logo-e{font-size:22px;line-height:1}.wb-hnav{display:flex;gap:2px;margin-left:auto;flex:none}.wb-hnav button{border:0;background:none;color:inherit;font:inherit;font-size:13px;font-weight:600;display:flex;align-items:center;gap:5px;padding:6px 10px;border-radius:99px;cursor:pointer;opacity:.85}.wb-hnav button:hover{background:var(--tint);opacity:1}.wb-hnav i{font-style:normal;font-size:18px;line-height:1}
.wb-tabs{flex-wrap:wrap}.wb-fline{flex:0 0 100%;text-align:center;font-size:11.5px;opacity:.6;padding:4px 8px 0}.wb-ftext{justify-content:center;gap:6px}.wb-ftext button{flex:0 1 auto;display:flex;gap:6px;align-items:center;padding:6px 12px;border-radius:99px;font-size:13px}.wb-ftext button i{padding:0;font-size:15px;background:none!important}
.wb.windows .wb-tabs{flex-wrap:nowrap}.wb.windows .wb-fline{flex:none;margin-top:auto;text-align:left;padding:8px 14px 0}
.wb-badge{position:absolute;top:-1px;left:calc(50% + 6px);min-width:18px;height:18px;border-radius:99px;background:#e03131;color:#fff;font-size:11px;font-weight:800;display:grid;place-items:center;padding:0 5px;font-style:normal;line-height:1}
.wb.windows .wb-tabs{flex-direction:column;width:220px;border-top:0;border-right:1px solid var(--line);padding:16px 12px;gap:4px;order:-1}.wb.windows .wb-tabs button{flex:none;display:flex;gap:12px;align-items:center;justify-content:flex-start;padding:11px 14px;border-radius:12px;font-size:15px;text-align:left}.wb.windows .wb-tabs button i{padding:0;font-size:19px;background:none!important;width:24px}.wb.windows .wb-tabs button.on{background:var(--tint)}.wb.windows .wb-tabs button:hover{opacity:1}.wb.windows .wb-badge{position:static;margin-left:auto}
.wb-toast{position:absolute;left:50%;bottom:84px;transform:translateX(-50%);background:rgba(20,20,20,.92);color:#fff;padding:11px 18px;border-radius:99px;font-size:14px;font-weight:600;z-index:60;max-width:90%;box-shadow:0 8px 24px rgba(0,0,0,.25)}.wb-evt{position:absolute;right:2px;top:2px;font-style:normal;font-size:12px;background:#fff;border-radius:99px;padding:0 3px;box-shadow:0 1px 3px rgba(0,0,0,.3)}
.wb-ph{border:2px dashed rgba(0,0,0,.2);display:grid;place-items:center;font-size:13px;opacity:.7;border-radius:10px;padding:10px;text-align:center}
.wb-cart{display:grid;gap:12px}.wb-line{display:grid;grid-template-columns:1fr auto;gap:4px 12px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:12px 14px}.wb-line b{font-size:15px}.wb-line small{opacity:.6}.wb-step{display:flex;align-items:center;gap:10px;grid-row:1/3;grid-column:2}.wb-step button{width:34px;height:34px;border-radius:50%;border:1px solid var(--line);background:var(--bg);font-size:18px;color:inherit;cursor:pointer}.wb-step span{min-width:20px;text-align:center;font-weight:800}
.wb-sum{display:flex;justify-content:space-between;font-size:18px;font-weight:800;padding:6px 4px}.wb-form{display:grid;gap:10px}.wb-form input,.wb-form textarea{width:100%;font:inherit;font-size:16px;padding:12px 14px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:inherit;outline:none}.wb-form input:focus,.wb-form textarea:focus{border-color:var(--brand);box-shadow:0 0 0 3px var(--tint)}
.wb-empty{display:grid;gap:8px;justify-items:center;text-align:center;padding:40px 16px;opacity:.75}.wb-empty i{font-style:normal;font-size:44px}
.wb-pop{position:fixed;inset:0;background:rgba(0,0,0,.5);-webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px);display:grid;place-items:center;z-index:50;padding:20px}.wb-pop div{background:var(--card,#fff);color:var(--text,#111);border-radius:22px;padding:24px;max-width:340px;width:100%;text-align:center;display:grid;gap:10px;box-shadow:0 20px 50px rgba(0,0,0,.3)}.wb-pop code{font-size:22px;font-weight:800;letter-spacing:.08em;border:2px dashed var(--brand,#3b5bdb);border-radius:10px;padding:8px}`;
  const okSrc = (u) => typeof u === "string" && /^(https?:\/\/|\/(?!\/)|art:\S+)/i.test(u);
  // art:<emoji>:<words>  is a drawn picture in the app's own colours (no photo needed): soft gradient, light shapes and one big symbol. Offline, instant, never a broken box.
  const hue = (str) => { let h = 7; for (const c of str) h = (h * 31 + c.codePointAt(0)) % 360; return h; };
  const artOf = (u, theme, side) => {
    const m = /^art:([^:]{1,12}):?(.*)$/i.exec(u); if (!m) return u;
    const brand = (theme && theme.brand) || "#3b5bdb", seed = m[2] || m[1], r = hue(seed), a = 18 + (r % 40), b = 12 + ((r * 7) % 36);
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${brand}"/><stop offset="1" stop-color="hsl(${(r + 40) % 360} 70% 38%)"/></linearGradient></defs>`
      + `<rect width="400" height="300" fill="url(#g)"/><circle cx="${60 + a * 3}" cy="${40 + b}" r="${90 + a}" fill="#fff" opacity=".10"/><circle cx="${340 - b * 2}" cy="${260 - a}" r="${110 + b}" fill="#000" opacity=".10"/><circle cx="${300 - a}" cy="70" r="34" fill="#fff" opacity=".12"/>`
      + `<text x="${side ? 318 : 200}" y="${side ? 205 : 178}" font-size="${side ? 120 : 120}" opacity="${side ? .55 : 1}" text-anchor="middle" font-family="Apple Color Emoji,Segoe UI Emoji,Noto Color Emoji,sans-serif">${m[1].replace(/[<&>]/g, "")}</text></svg>`;
    return "data:image/svg+xml," + encodeURIComponent(svg);
  };
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
  const platformOf = () => (innerWidth <= 720 ? "android" : "windows");
  function style(node, s, theme, extra) {
    s = s || {};
    if (s.bg && s.bg2) node.style.background = `linear-gradient(${s.angle != null ? s.angle : 135}deg, ${s.bg}, ${s.bg2})`; else if (s.bg) node.style.background = s.bg;
    if (s.color) node.style.color = s.color;
    if (s.border) node.style.border = `${s.bw || 1}px solid ${s.border}`;
    if (s.shadow) node.style.boxShadow = ["", "0 1px 4px rgba(0,0,0,.14)", "0 6px 18px rgba(0,0,0,.18)", "0 14px 34px rgba(0,0,0,.26)"][s.shadow] || "";
    node.style.borderRadius = (s.radius != null ? s.radius : extra && extra.r != null ? extra.r : 0) + "px";
    if (s.size) node.style.fontSize = s.size + "px";
    if (s.weight) node.style.fontWeight = s.weight;
    if (s.align) { node.style.textAlign = s.align; node.style.justifyContent = { left: "flex-start", center: "center", right: "flex-end" }[s.align]; }
    if (s.opacity != null) node.style.opacity = s.opacity;
  }
  function follow(link, ctx, item) {
    if (!link || ctx.edit) return;
    if (link.startsWith("page:")) return ctx.go(link.slice(5));
    if (link.startsWith("app:")) { const h = WB.handlers[link.slice(4)]; return h ? h(item) : console.warn("WB: no handler " + link); }
    if (/^(https?:|tel:|mailto:)/.test(link)) window.open(link, "_blank", "noopener");
  }
  /* Events: what happens on a trigger. A fixed list of steps (designs.py ACTIONS); nothing else can run. */
  WB.vars = WB.vars || {};
  function toast(ctx, text) {
    const t = el("div", "wb-toast", text); (ctx.wb || document.body).append(t); setTimeout(() => t.remove(), 2600);
  }
  WB.scrollTo = function (ctx, id) {                                       // scroll to a section of the page by its element id
    const n = ctx.canvas && ctx.canvas.querySelector(`[data-eid="${id}"]`);
    if (n && ctx.scroll) ctx.scroll.scrollTo({ top: Math.max(0, n.offsetTop - 8), behavior: "smooth" });
  };
  WB.run = function (steps, ctx, item) {
    if (ctx.edit) return;
    const byId = (id) => ctx.canvas && ctx.canvas.querySelector(`[data-eid="${id}"]`);
    for (const a of steps || []) {
      if (a.act === "go") { if (a.page) ctx.go(a.page); }
      else if (a.act === "back") history.back();
      else if (a.act === "popup") showPopup({ text: a.title, message: a.text, code: a.code, label: a.button }, ctx, 0, true);
      else if (a.act === "link") follow(a.url, ctx, item);
      else if (a.act === "filter") { ctx.filter.value = a.value && !/^(all|everything)$/i.test(a.value) ? a.value : ""; ctx.chips.forEach((f) => f()); ctx.lists.forEach((l) => l()); }
      else if (a.act === "show" || a.act === "hide" || a.act === "toggle") { const n = byId(a.target); if (n) n.style.display = a.act === "show" ? "" : a.act === "hide" ? "none" : (n.style.display === "none" ? "" : "none"); }
      else if (a.act === "scroll") { const n = byId(a.target); if (n && ctx.scroll) ctx.scroll.scrollTo({ top: n.offsetTop - 8, behavior: "smooth" }); }
      else if (a.act === "toast") toast(ctx, a.text || "");
      else if (a.act === "call") { const h = WB.handlers[a.handler]; if (h) h(item, ctx); else console.warn("WB: no handler " + a.handler); }
      else if (a.act === "set") WB.vars[a.var] = a.value;
      else if (a.act === "if") WB.run(String(WB.vars[a.var] ?? "") === String(a.equals) ? a.then : a.else, ctx, item);
    }
  };
  const when = (e, on) => (e.events || []).filter((v) => v.on === on);
  async function getItems(e, ctx, more) {
    if (!e.source) return [];
    try {
      const r = await fetch((ctx.base || "") + e.source, { headers: { accept: "application/json" } });
      const d = await r.json();
      return (Array.isArray(d) ? d : d.items || []).slice(0, more || e.limit || 6);
    } catch (_) { return []; }
  }
  function build(e, ctx) {
    const t = e.type, s = e.style || {}, r = ctx.theme.radius, box = el("div", "wb-el"), f = e.fields || {};
    box.dataset.eid = e.id; box.dataset.t = t;
    box.style.cssText += `left:${e.x}%;top:${e.y}px;width:${e.w}%;height:${e.h}px;z-index:${e.z || 1}`;
    if (t === "text") { const d = el("div", "wb-text", e.text || ""); box.append(d); style(box, s); box.style.fontSize = (s.size || 16) + "px"; }
    else if (t === "button") { const b = el("button", "wb-btn", e.label || e.text || "Button"); b.style.cssText = "width:100%;height:100%;font-size:inherit"; style(b, s, ctx.theme, { r }); b.style.borderRadius = (s.radius != null ? s.radius : r) + "px"; box.style.overflow = "visible"; box.append(b); box.onclick = () => follow(e.link, ctx); }
    else if (t === "image") { if (okSrc(e.src)) { const i = el("img"); i.src = artOf(e.src, ctx.theme); i.alt = e.label || ""; i.loading = "lazy"; box.append(i); } else box.append(el("div", "wb-ph", "Picture")); style(box, s, ctx.theme, { r }); box.onclick = () => follow(e.link, ctx); }
    else if (t === "video") { if (okSrc(e.src)) { const v = el("video"); v.src = e.src; v.controls = !ctx.edit; v.playsInline = true; v.preload = "metadata"; v.muted = !!ctx.edit; box.append(v); } else box.append(el("div", "wb-ph", "Video")); style(box, s, ctx.theme, { r }); }
    else if (t === "box") style(box, Object.assign({ bg: "rgba(0,0,0,.06)" }, s), ctx.theme, { r });
    else if (t === "chips" || t === "rail") {
      const row = el("div", t === "rail" ? "wb-rail" : "wb-chips"); row.style.height = "100%";
      const paint = () => row.querySelectorAll(".wb-chip").forEach((c) => c.classList.toggle("on", (ctx.filter.value || "") === (c.dataset.v || "")));
      for (const it of e.items || []) {
        const all = /^(all|everything|all items)$/i.test(it), c = el("button", "wb-chip", it); c.dataset.v = all ? "" : it;
        c.onclick = () => { if (ctx.edit) return; ctx.filter.value = ctx.filter.value === c.dataset.v ? "" : c.dataset.v; ctx.chips.forEach((f) => f()); ctx.lists.forEach((l) => l()); if (WB.handlers.chip) WB.handlers.chip(it); };
        style(c, s, ctx.theme); row.append(c);
      }
      ctx.chips.push(paint); paint(); box.style.overflow = t === "rail" ? "hidden" : "visible"; box.append(row);
    }
    else if (t === "banner") {
      const row = el("div", "wb-slides"); box.style.borderRadius = (s.radius != null ? s.radius : r) + "px";
      for (const sl of e.slides && e.slides.length ? e.slides : [{ title: "Banner", text: "Edit this banner" }]) {
        const d = el("div", "wb-slide"); if (sl.bg) d.style.background = sl.bg; if (sl.color) d.style.color = sl.color; if (s.bg && !sl.bg) d.style.background = s.bg;
        if (okSrc(sl.src)) { const i = el("img"); i.src = artOf(sl.src, ctx.theme, true); i.alt = ""; i.loading = "lazy"; d.append(i); }
        if (sl.title) d.append(el("b", "", sl.title)); if (sl.text) d.append(el("span", "", sl.text));
        if (sl.button) { const b = el("button", "wb-btn", sl.button); b.onclick = (ev) => { ev.stopPropagation(); follow(sl.link, ctx); }; d.append(b); }
        d.onclick = () => follow(sl.link, ctx); row.append(d);
      }
      box.append(row);
    }
    else if (t === "list") {
      const grid = el("div", "wb-grid"); grid.style.gridTemplateColumns = `repeat(${e.cols || 2},1fr)`; grid.style.gridAutoRows = (e.cardH || 200) + "px"; if ((e.cols || 2) === 1) grid.classList.add("row"); box.style.overflow = "visible"; box.append(grid);
      if (!ctx.edit) for (let i = 0; i < Math.min(e.limit || 6, e.cols || 2); i++) grid.append(el("div", "wb-sk"));
      ctx.pending.push(getItems(e, ctx, e.filter ? 200 : 0).then((all) => {
        if (!all.length && ctx.edit) all = Array.from({ length: Math.min(e.limit || 6, 4) }, (_, i) => ({ [f.title || "name"]: "Item " + (i + 1), [f.sub || "sub"]: "Details", [f.price || "price"]: 99 }));
        const fill = () => {
          grid.replaceChildren();
          const want = (ctx.filter.value || "").toLowerCase(), items = (e.filter && want ? all.filter((it) => String(it[e.filter] ?? "").toLowerCase() === want) : all).slice(0, e.limit || 6);
          if (!items.length && !all.length && !ctx.edit) grid.append(el("div", "wb-ph", "Nothing here yet"));
          if (!items.length && all.length) grid.append(el("div", "wb-ph", "Nothing here yet"));
          for (const it of items) {
            const c = el("div", "wb-card"), pic = el("div", "pic"), tx = el("div", "t"); c.style.borderRadius = r + "px";
            const im = it[f.image || "image"] || it.photo, nm = String(it[f.title || "name"] ?? it.title ?? "");
            const initial = () => { pic.className = "pic ph"; pic.replaceChildren(document.createTextNode((nm.trim()[0] || "•").toUpperCase())); };
            if (okSrc(im)) { const i = el("img"); i.src = artOf(im, ctx.theme); i.alt = ""; i.loading = "lazy"; i.onerror = () => { initial(); ctx.reflow(); }; pic.append(i); } else initial();
            tx.append(el("b", "", String(it[f.title || "name"] ?? it.title ?? ""))); if (f.sub && it[f.sub] != null) tx.append(el("small", "", String(it[f.sub])));
            const pr = it[f.price || "price"]; if (pr != null && pr !== "") tx.append(el("span", "p", (typeof pr === "number" ? pr.toLocaleString() : String(pr))));
            c.append(pic, tx); if (e.add && !ctx.edit && pr != null && pr !== "") { const ab = el("button", "wb-add", "+"); ab.setAttribute("aria-label", "Add " + nm + " to cart"); ab.onclick = (ev) => { ev.stopPropagation(); WB.cart.add({ name: nm, price: Number(pr) || 0, sub: f.sub && it[f.sub] != null ? String(it[f.sub]) : "" }, ctx); }; c.append(ab); }
            c.onclick = () => { if (ctx.edit) return; if (f.link && it[f.link]) follow(String(it[f.link]), ctx, it); else if (WB.handlers.open) WB.handlers.open(it); }; grid.append(c);
          }
        };
        ctx.lists.push(() => { fill(); ctx.reflow(); }); fill();
      }));
    }
    else if (t === "coupon") { if (ctx.edit) { box.append(el("div", "wb-ph", "🎟 Coupon pop-up: " + (e.code || "CODE"))); box.style.overflow = "visible"; } else { box.style.display = "none"; ctx.popups.push(e); } }
    else if (t === "custom") { const fn = WB.components[e.name]; if (fn && !ctx.edit) fn(box, e, ctx); else box.append(el("div", "wb-ph", "App part: " + (e.name || "custom"))); }
    if (e.hidden && !ctx.edit) box.style.display = "none";
    const taps = when(e, "tap");
    if (taps.length && !ctx.edit) { box.style.cursor = "pointer"; box.addEventListener("click", () => taps.forEach((v) => WB.run(v.do, ctx))); }
    if (taps.length && ctx.edit) { const m = el("i", "wb-evt", "⚡"); m.title = "Has events"; box.append(m); }
    return box;
  }
  /* The cart: kept on the customer's device; an order is sent to the app's private orders list (live_proxy  POST __wb/order/<list>). */
  const money = (n) => (Math.round(n * 100) / 100).toLocaleString(undefined, { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 });
  const C = WB.cart = WB.cart || { subs: [], key: "wb_cart", app: "" };
  C.read = () => { try { const v = JSON.parse(localStorage.getItem(C.key) || "[]"); return Array.isArray(v) ? v.filter((l) => l && typeof l.name === "string").slice(0, 60) : []; } catch (_) { return C.mem || []; } };
  C.write = (v) => { C.mem = v; try { localStorage.setItem(C.key, JSON.stringify(v)); } catch (_) { /* private mode: kept for this visit */ } C.subs.forEach((f) => f()); };
  C.count = () => C.read().reduce((n, l) => n + (l.qty || 0), 0);
  C.add = (it, ctx) => { const v = C.read(), l = v.find((x) => x.name === it.name && x.price === it.price); if (l) l.qty = Math.min(99, l.qty + 1); else v.push({ name: it.name, price: it.price, sub: it.sub || "", qty: 1 }); C.write(v); if (ctx) toast(ctx, "Added: " + it.name); };
  WB.components.cart = (box, e, ctx) => {
    box.style.overflow = "visible"; box.style.height = "auto";
    const root = el("div", "wb-cart"); box.append(root); let done = false;
    const paint = () => {
      root.replaceChildren(); const v = C.read();
      if (done) { const d = el("div", "wb-empty"); d.append(el("i", "", "✅"), el("b", "", "Order sent"), el("span", "", "Thank you. We have your order and will contact you soon.")); root.append(d); return ctx.reflow(); }
      if (!v.length) { const d = el("div", "wb-empty"); d.append(el("i", "", "🛒"), el("b", "", "Your cart is empty"), el("span", "", "Add something you like and it will show up here.")); root.append(d); return ctx.reflow(); }
      let total = 0;
      for (const l of v) {
        total += l.price * l.qty; const row = el("div", "wb-line"), st = el("div", "wb-step");
        const mk = (t, d) => Object.assign(el("button", "", t), { onclick: () => { l.qty += d; C.write(v.filter((x) => x.qty > 0)); } });
        st.append(mk("−", -1), el("span", "", String(l.qty)), mk("+", 1)); row.append(el("b", "", l.name), st, el("small", "", l.price ? money(l.price * l.qty) : "")); root.append(row);
      }
      root.append(Object.assign(el("div", "wb-sum"), { innerHTML: "" })); root.lastChild.append(el("span", "", "Total"), el("span", "", money(total)));
      const form = el("form", "wb-form"), inp = (ph, name, tag, req) => { const i = el(tag || "input"); i.placeholder = ph; i.name = name; i.required = !!req; if (tag === "textarea") i.rows = 2; if (name === "phone") i.type = "tel"; form.append(i); return i; };
      const fn = inp("Your name", "customer", 0, true), fp = inp("Phone number", "phone"), fa = inp("Address or note", "address", "textarea");
      const go = el("button", "wb-btn", "Place order"); go.style.cssText = "width:100%;height:50px;border-radius:" + ctx.theme.radius + "px;font-size:16px"; const msg = el("small", "", ""); form.append(go, msg); root.append(form);
      form.onsubmit = async (ev) => {
        ev.preventDefault(); go.disabled = true; msg.textContent = "Sending…";
        try {
          const r = await fetch((ctx.base || "") + "/__wb/order/" + (e.orders || "orders"), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ customer: fn.value, phone: fp.value, address: fa.value, total: total, items: v.map((l) => `${l.qty} × ${l.name}` + (l.price ? ` — ${money(l.price * l.qty)}` : "")).join("\n") }) });
          if (!r.ok) { let m = ""; try { m = (await r.json()).detail; } catch (_) { /* no body */ } throw new Error(m || "The order could not be sent."); }
          C.write([]); done = true; paint();
        } catch (x) { msg.textContent = x.message || "The order could not be sent."; msg.style.color = "#e03131"; go.disabled = false; }
      };
      ctx.reflow();
    };
    const sub = () => { if (box.isConnected) paint(); else C.subs = C.subs.filter((f) => f !== sub); }; C.subs.push(sub); paint();
  };
  function showPopup(e, ctx, delay, always) {
    const key = `wb_coupon_${ctx.app}_${e.id}`;
    if (!always) { try { if (localStorage.getItem(key)) return; } catch (_) { /* private mode: shown every time */ } }
    setTimeout(() => {
      const ov = el("div", "wb-pop"), card = el("div"); ov.style.setProperty("--brand", ctx.theme.brand);
      card.append(el("b", "", e.text || "A gift for you"), el("span", "", e.message || ""), el("code", "", e.code || ""), Object.assign(el("button", "wb-btn", e.label || "Got it"), { onclick: () => { ov.remove(); if (!always) { try { localStorage.setItem(key, "1"); } catch (_) { /* ignore */ } } } }));
      card.lastChild.style.cssText = "height:42px;border-radius:99px;background:" + ctx.theme.brand; ov.append(card); ov.onclick = (ev) => { if (ev.target === ov) ov.remove(); }; document.body.append(ov);
    }, (delay != null ? delay : e.delay || 0) * 1000);
  }
  const popup = (e, ctx) => showPopup(e, ctx);
  /* Layout that adapts: the designer places things at exact spots; on a real screen text wraps longer, lists have fewer or more cards, the cart grows.
     Each thing that is taller or shorter than designed moves what sits below it (and overlaps it sideways) down or up, and the page grows to fit, so nothing is cut off or overlaps. */
  function reflow(parts, canvas, ctx) {
    if (ctx.edit || !parts.length) return;
    const flex = parts.filter((p) => ["text", "list", "custom"].includes(p.e.type));
    flex.forEach((p) => { p.box.style.height = "auto"; });
    flex.forEach((p) => { const h = p.box.offsetHeight; p.nh = p.e.type === "text" ? Math.max(p.e.h || 0, h) : p.e.type === "custom" ? Math.max(h, 120) : h; });
    for (const p of parts) { if (p.nh == null) p.nh = p.e.h || 48; p.y = p.e.y || 0; p.h0 = p.e.h || 48; p.x0 = p.e.x || 0; p.x1 = p.x0 + (p.e.w || 100); }
    const sorted = parts.slice().sort((a, b) => a.y - b.y || a.x0 - b.x0);
    const above = (j, i) => j !== i && j.y + j.h0 <= i.y + 2 && j.x0 < i.x1 - 0.5 && j.x1 > i.x0 + 0.5;
    for (const i of sorted) {
      const cand = sorted.filter((j) => j.top != null && above(j, i)).filter((j) => !sorted.some((k) => k !== j && k.top != null && above(k, i) && above(j, k)));
      i.top = cand.length ? Math.max(...cand.map((j) => j.top + j.nh + (i.y - (j.y + j.h0)))) : i.y;
    }
    let bottom = 300;
    for (const p of parts) { p.box.style.top = p.top + "px"; if (p.nh !== p.h0 || p.box.style.height === "auto") p.box.style.height = p.nh + "px"; else p.box.style.height = p.h0 + "px"; bottom = Math.max(bottom, p.top + p.nh); }
    canvas.style.height = bottom + 28 + "px";
  }
  /* Draws one page. Returns {ctx, done} (done resolves when lists have loaded). */
  WB.render = function (root, design, pageId, opts) {
    opts = opts || {};
    if (!document.getElementById("wb-css")) { const st = el("style"); st.id = "wb-css"; st.textContent = CSS; document.head.append(st); }
    const theme = design.theme || {}, page = design.pages.find((p) => p.id === pageId) || design.pages[0];
    const ctx = { app: opts.app || "", base: opts.base || "", edit: !!opts.edit, theme, pending: [], popups: [], lists: [], chips: [], filter: { value: "" }, go: opts.go || (() => {}), page };
    root.replaceChildren();
    const wb = el("div", `wb ${opts.platform || "android"} ${theme.font || ""}${opts.edit ? " edit" : ""}`);
    C.key = "wb_cart_" + (opts.app || "app");
    wb.style.cssText += `--brand:${theme.brand};--bg:${theme.bg};--text:${theme.text};--card:${theme.card};--r:${theme.radius}px;`;
    const main = el("div", "wb-main"), top = page.top || {};
    const chrome = design.chrome || {}, hd = chrome.header || null, ft = chrome.footer || null;
    const hasCart = (pid) => { const pg = design.pages.find((x) => x.id === pid); return !!pg && pg.elements.some((x) => x.name === "cart"); };
    const open = (it) => {                                                  // an entry of the header or footer: a page, a section of a page (anchor) or a link
      if (ctx.edit) return;
      if (it.link) return follow(it.link, ctx);
      if (it.anchor && it.page === page.id) return WB.scrollTo(ctx, it.anchor);
      if (it.anchor) WB.vars.__anchor = it.anchor;
      if (it.page) ctx.go(it.page);
    };
    if (top.show !== false && !(hd && hd.show === false)) {
      const bar = el("div", "wb-top"); const bg = (hd && hd.bg) || top.bg, fg = (hd && hd.color) || top.color; if (bg) bar.style.background = bg; if (fg) bar.style.color = fg;
      if (top.back && !ctx.edit) { const b = el("button", "", "‹"); b.onclick = () => history.back(); bar.append(b); }
      if (hd && hd.logo) { if (/^(https?:)?\//.test(hd.logo)) { const im = el("img", "wb-logo"); im.src = hd.logo; im.alt = ""; bar.append(im); } else bar.append(el("span", "wb-logo-e", hd.logo)); }
      bar.append(el("span", "wb-title", (hd && hd.title) || top.title || page.title));
      if (hd && hd.items && hd.items.length) { const nav = el("nav", "wb-hnav"); for (const it of hd.items) { const b = el("button", "", ""); if (it.icon) b.append(el("i", "", it.icon)); if (it.label) b.append(el("span", "", it.label)); b.title = it.label || ""; b.onclick = () => open(it); nav.append(b); } bar.append(nav); }
      main.append(bar);
    }
    const scroll = el("div", "wb-scroll"), canvas = el("div", "wb-canvas");
    canvas.style.height = Math.max(300, ...page.elements.map((e) => (e.y || 0) + (e.h || 48) + 90)) + "px";
    let parts = []; ctx.reflow = () => reflow(parts, canvas, ctx);
    parts = page.elements.map((e) => { const box = build(e, ctx); canvas.append(box); return { e, box }; });
    scroll.append(canvas); main.append(scroll);
    const tabs = ft && ft.show === false ? [] : design.pages.filter((p) => p.tab);
    wb.append(main);
    if (ft && ft.show !== false && ft.items && ft.items.length) {
      const bar = el("div", "wb-tabs" + (ft.style === "text" ? " wb-ftext" : ""));
      if (ft.bg) bar.style.background = ft.bg; if (ft.color) bar.style.color = ft.color;
      for (const it of ft.items) {
        const b = el("button", it.page === page.id && !it.anchor ? "on" : ""); if (ft.style !== "text" || it.icon) b.append(el("i", "", it.icon || "•")); b.append(el("span", "", it.label || ""));
        b.onclick = () => open(it);
        if (!ctx.edit && it.page && !it.anchor && hasCart(it.page)) { const bd = el("em", "wb-badge"), up = () => { const n = C.count(); bd.textContent = n > 99 ? "99+" : String(n); bd.style.display = n ? "" : "none"; }; up(); b.append(bd); C.subs.push(() => { if (b.isConnected) up(); }); }
        bar.append(b);
      }
      if (ft.text) bar.append(el("div", "wb-fline", ft.text));
      wb.append(bar);
    } else if (ft && ft.show !== false && ft.text && !tabs.length) { const bar = el("div", "wb-tabs wb-ftext"); bar.append(el("div", "wb-fline", ft.text)); wb.append(bar); }
    else if (tabs.length) { const bar = el("div", "wb-tabs"); if (ft && ft.bg) bar.style.background = ft.bg; if (ft && ft.color) bar.style.color = ft.color; for (const p of tabs) { const b = el("button", p.id === page.id ? "on" : ""); b.append(el("i", "", p.icon || "•"), el("span", "", p.title)); b.dataset.p = p.id; b.onclick = () => ctx.go(p.id); if (!ctx.edit && p.elements.some((x) => x.name === "cart")) { const bd = el("em", "wb-badge"), up = () => { const n = C.count(); bd.textContent = n > 99 ? "99+" : String(n); bd.style.display = n ? "" : "none"; }; up(); b.append(bd); C.subs.push(() => { if (b.isConnected) up(); }); } bar.append(b); } if (ft && ft.text) bar.append(el("div", "wb-fline", ft.text)); wb.append(bar); }
    root.append(wb); ctx.canvas = canvas; ctx.scroll = scroll;
    ctx.wb = wb;
    if (!ctx.edit) {
      ctx.reflow();
      if (window.ResizeObserver) { let w = canvas.clientWidth; const ro = new ResizeObserver(() => { if (!wb.isConnected) return ro.disconnect(); if (canvas.clientWidth !== w) { w = canvas.clientWidth; ctx.reflow(); } }); ro.observe(canvas); }
      if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => ctx.reflow());
      ctx.pending.length && Promise.all(ctx.pending).then(() => ctx.reflow());
      if (WB.vars.__anchor) { const a = WB.vars.__anchor; delete WB.vars.__anchor; setTimeout(() => WB.scrollTo(ctx, a), 60); setTimeout(() => WB.scrollTo(ctx, a), 450); }     // arriving from another page's footer or header entry
    }
    if (!ctx.edit) {
      ctx.popups.forEach((p) => popup(p, ctx));
      for (const v of when(page, "open")) setTimeout(() => WB.run(v.do, ctx), 0);
      for (const v of when(page, "timer")) setTimeout(() => WB.run(v.do, ctx), (v.after || 0) * 1000);
    }
    return { ctx, done: Promise.all(ctx.pending) };
  };
  /* Mounts a live app: loads the published design, follows #/page in the address. */
  WB.mount = async function (root, opts) {
    opts = opts || {};
    const platform = opts.platform && opts.platform !== "auto" ? opts.platform : platformOf();
    if (root === document.getElementById("wb-app")) {                                   // a real app page: fill the visible screen, respect notches
      const vp = document.querySelector('meta[name="viewport"]'); if (vp && !/viewport-fit/.test(vp.content)) vp.content += ",viewport-fit=cover";
      document.documentElement.style.height = "100%"; document.body.style.cssText += ";margin:0;min-height:100%";
    }
    let design = opts.design;
    if (!design) {
      const r = await fetch(`${KIT}design/${platform}.json`);
      if (!r.ok) { root.textContent = "This app has no screens published yet."; return; }
      design = await r.json();
    }
    const live = (location.pathname.match(/^\/live\/[a-z0-9]+/) || [""])[0];               // served under /live/<id>/ (no hosting domain): the app's own API lives there
    const show = () => WB.render(root, design, (location.hash.match(/^#\/([a-z0-9_-]+)/) || [])[1] || design.pages[0].id, { app: opts.app, platform, base: opts.base || live, go: (id) => { location.hash = "#/" + id; } });
    addEventListener("hashchange", show); show();
  };
  const auto = document.getElementById("wb-app");
  if (auto && script && /__wb\/render\.js/.test(script.src)) WB.mount(auto, { platform: script.dataset.platform || "auto", base: script.dataset.base || "" });
})();
