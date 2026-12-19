// Manage app > Hosting: the two places an owner connects their app to the outside world.
//   databaseBlock: pick where the app's data lives (this server's file, or the owner's own online database) and test the address.
//   envBlock: environment variables, as a box view you edit or a .env file you upload, then one "Save and deploy".
// Values are write-only: once saved only the names come back.
import { h, icon, toast, confirmDialog, timeAgo } from "./dom.js";
import { parseEnv } from "./envfile.js";

const sel = (options, value, label) => {
  const el = h("select", { "aria-label": label }, ...options.map(([v, t]) => h("option", { value: v }, t)));
  el.value = value;
  return el;
};

export function databaseBlock({ s, post, busy, fail, paint }) {
  const d = s.data || {};
  const online = d.engines ? d.engines.filter((e) => !e.local) : [];
  const providers = d.providers || [];
  const mode = sel([["local", "On this server (a file, simplest)"], ["provider", "My own online database"]], d.mode || "local", "Where the data lives");
  const provider = sel(providers.map((p) => [p.id, p.label]), d.provider || providers[0]?.id || "", "Database provider");
  const engine = sel(online.map((e) => [e.id, e.label]), d.engine && d.engine !== "sqlite" ? d.engine : online[0]?.id || "postgres", "Database type");
  const address = h("input", { type: "password", maxlength: "8000", autocomplete: "new-password", "aria-label": "Database address" });
  const hint = h("p", { class: "faint", style: { fontSize: "13px", margin: "4px 0 0" } });
  const result = h("div", { class: "faint", style: { margin: "8px 0", minHeight: "1.2em" }, role: "status" });
  const onlineFields = h("div");
  const engineField = h("div", { class: "field" }, h("label", null, "Database type"), engine);

  const sync = () => {
    const on = mode.value === "provider";
    onlineFields.style.display = on ? "" : "none";
    const p = providers.find((x) => x.id === provider.value);
    if (p && p.engine) engine.value = p.engine;
    engineField.style.display = p && p.engine ? "none" : "";
    hint.textContent = p ? p.hint : "";
    address.placeholder = d.has_address && d.mode === "provider" ? "An address is saved. Paste a new one to replace it." : "Paste the connection address";
  };
  mode.onchange = sync; provider.onchange = sync;
  onlineFields.append(h("div", { class: "fields" }, h("div", { class: "field" }, h("label", null, "Provider"), provider), engineField,
    h("div", { class: "field", style: { gridColumn: "1 / -1" } }, h("label", null, "Connection address"), address, hint)));

  const test = h("button", { class: "btn small", type: "button" }, "Test connection");
  test.onclick = busy(test, "Testing…", async () => {
    result.className = "faint"; result.textContent = "";
    if (!address.value.trim()) { result.textContent = "Paste the address first. A saved address is never shown, so it cannot be re-tested."; return; }
    try {
      const r = await post("/data/test", { engine: engine.value, value: address.value });
      result.className = r.ok ? "" : "form-error"; result.textContent = (r.ok ? "✓ " : "") + r.message;
    } catch (e) { fail(e); }
  });
  const save = h("button", { class: "btn", type: "button" }, "Save database");
  save.onclick = busy(save, "Saving…", async () => {
    try {
      const r = await post("/data", { mode: mode.value, engine: mode.value === "local" ? "sqlite" : engine.value, provider: mode.value === "local" ? "" : provider.value, value: mode.value === "local" ? "" : address.value });
      if (r.changed) toast("Saved. The app now uses a different database: its old data stays where it was and is not copied over.", { timeout: 9000 });
      else toast("Saved. Press Save and deploy below (or Restart) so the app uses it.");
      await paint();
    } catch (e) { fail(e); }
  });
  const status = d.configured ? `Now: ${d.mode === "provider" ? (providers.find((p) => p.id === d.provider)?.label || "your online database") + (d.has_address ? " · address saved" : " · no address saved yet") : "a file on this server"}.` : "Not chosen yet: the app uses a file on this server.";
  sync();
  return h("div", null,
    h("h4", { style: { margin: "18px 0 4px" } }, "Database connection"),
    h("p", { class: "muted", style: { marginBottom: "8px", maxWidth: "62ch" } }, "Where your app keeps its data. Choose your own online database (Supabase, Neon, MongoDB Atlas and others) and paste its address. It is tested before it is saved, encrypted, and handed to your app as DATABASE_URL (or REDIS_URL)."),
    h("p", { class: "faint", style: { margin: "0 0 8px" } }, status),
    h("div", { class: "fields" }, h("div", { class: "field" }, h("label", null, "Data lives"), mode)),
    onlineFields, result,
    h("div", { class: "btn-row", style: { display: "flex", gap: "8px", flexWrap: "wrap" } }, test, save));
}

export function envBlock({ s, post, busy, fail, paint, onChange }) {
  const saved = (s.secrets || []).map((k) => k.name);
  const rows = [];                                                          // {name, value, saved, needed, example, remove}
  const byName = (n) => rows.find((r) => r.name === n);
  const list = h("div"), loaded = h("div", { class: "faint", style: { margin: "6px 0" } });
  let managed = ["DATABASE_URL", "REDIS_URL", "FIREBASE_SERVICE_ACCOUNT"];

  const draw = () => {
    list.replaceChildren(...rows.map((r) => {
      const name = h("input", { type: "text", value: r.name, maxlength: "64", placeholder: "NAME", autocomplete: "off", "aria-label": "Variable name", ...(r.saved || r.needed ? { readonly: "" } : {}) });
      name.oninput = () => { r.name = name.value.toUpperCase().replace(/[^A-Z0-9_]/g, "_"); name.value = r.name; };
      const value = h("input", { type: "password", value: r.value, maxlength: "8000", autocomplete: "new-password", "aria-label": `Value of ${r.name || "the new variable"}`,
        placeholder: r.saved ? "saved · type to replace" : r.example ? `for example ${r.example}` : "Paste the value" });
      value.oninput = () => { r.value = value.value; };
      const tags = [r.saved ? h("span", { class: "tag ok" }, "saved") : r.needed ? h("span", { class: "tag bad" }, "needed") : null].filter(Boolean);
      const del = h("button", { class: "btn small danger", type: "button", "aria-label": `Remove ${r.name || "this row"}`, title: r.saved ? "Remove this saved variable" : "Remove row" },
        r.remove ? "Undo" : icon("trash"));
      del.onclick = () => {
        if (r.saved) r.remove = !r.remove; else if (r.needed) r.value = ""; else rows.splice(rows.indexOf(r), 1);
        draw();
      };
      return h("div", { class: "list-row", style: { gap: "8px", flexWrap: "wrap", alignItems: "center", opacity: r.remove ? ".55" : "1" } },
        h("div", { style: { flex: "1 1 180px" } }, name), h("div", { style: { flex: "2 1 220px" } }, value), ...tags,
        r.remove ? h("small", { class: "faint" }, "will be removed") : null, del);
    }), ...(rows.length ? [] : [h("div", { class: "empty-note" }, h("b", null, "No variables yet"), h("small", null, "Add one below, or upload a .env file."))]));
  };
  const add = h("button", { class: "btn small", type: "button" }, "+ Add variable");
  add.onclick = () => { rows.push({ name: "", value: "", saved: false, needed: false, example: "", remove: false }); draw(); list.querySelector(".list-row:last-child input")?.focus(); };

  saved.filter((n) => !managed.includes(n)).forEach((n) => rows.push({ name: n, value: "", saved: true, needed: false, example: "", remove: false }));
  post("/env").then((r) => {
    managed = r.managed || managed;
    for (let i = rows.length - 1; i >= 0; i--) if (managed.includes(rows[i].name)) rows.splice(i, 1);
    for (const n of r.needed || []) if (!byName(n.name)) rows.push({ name: n.name, value: "", saved: false, needed: true, example: n.example || "", remove: false });
    draw();
  }).catch(() => {});

  // .env file
  const file = h("input", { type: "file", accept: ".env,text/plain,.txt,.example", hidden: "" });
  const boxPane = h("div"), filePane = h("div");
  const tabBox = h("button", { class: "btn small", type: "button", role: "tab" }, "Box view");
  const tabFile = h("button", { class: "btn small", type: "button", role: "tab" }, ".env file");
  const show = (which) => {
    boxPane.style.display = which === "box" ? "" : "none"; filePane.style.display = which === "file" ? "" : "none";
    tabBox.className = `btn small${which === "box" ? " primary" : ""}`; tabFile.className = `btn small${which === "file" ? " primary" : ""}`;
    tabBox.setAttribute("aria-selected", String(which === "box")); tabFile.setAttribute("aria-selected", String(which === "file"));
  };
  tabBox.onclick = () => show("box"); tabFile.onclick = () => show("file");
  file.onchange = async () => {
    const f = file.files[0]; file.value = "";
    if (!f) return;
    if (f.size > 200_000) { toast("That file is too large for a .env file.", { kind: "bad" }); return; }
    const { vars, skipped } = parseEnv(await f.text());
    const names = Object.keys(vars), clash = names.filter((n) => managed.includes(n));
    let changed = 0;
    for (const n of names.filter((x) => !managed.includes(x))) {
      const r = byName(n);
      if (r) { r.value = vars[n]; r.remove = false; } else rows.push({ name: n, value: vars[n], saved: false, needed: false, example: "", remove: false });
      changed++;
    }
    const notes = [...(clash.length ? [`${clash.join(", ")}: set under Database connection`] : []), ...skipped];
    loaded.replaceChildren(h("b", null, `${changed} variable${changed === 1 ? "" : "s"} read from ${f.name}. `), "Check them in the box view, then press Save and deploy.",
      ...(notes.length ? [h("div", { class: "faint", style: { marginTop: "4px" } }, `Left out: ${notes.slice(0, 6).join(" · ")}${notes.length > 6 ? ` · and ${notes.length - 6} more` : ""}`)] : []));
    draw(); show("box");
  };
  filePane.append(h("p", { class: "muted", style: { maxWidth: "62ch", margin: "0 0 8px" } }, "Choose a .env file from your computer (lines like NAME=value). It is read in your browser and its values are filled into the box view, where you can change them before saving. The file itself is not stored or deployed."),
    file, h("button", { class: "btn", type: "button", onclick: () => file.click() }, icon("upload"), "Choose .env file"));
  boxPane.append(list, h("div", { style: { marginTop: "8px" } }, add));
  show("box");

  const deploy = h("button", { class: "btn primary", type: "button" }, "Save and deploy");
  deploy.onclick = busy(deploy, "Saving…", async () => {
    const set = {}, remove = [];
    for (const r of rows) {
      if (r.remove) remove.push(r.name);
      else if (r.value && r.name) set[r.name] = r.value;
      else if (!r.saved && !r.needed && (r.name || r.value)) { toast(`${r.name || "A new row"} needs both a name and a value.`, { kind: "bad" }); return; }
    }
    if (remove.length && !(await confirmDialog(`Remove ${remove.length} variable${remove.length === 1 ? "" : "s"}?`, `${remove.join(", ")} will no longer reach the app.`, "Remove and deploy", true))) return;
    try {
      const r = await post("/env/save", { set, remove, deploy: true });
      const what = `${r.saved.length} saved${r.removed.length ? `, ${r.removed.length} removed` : ""}`;
      if (r.deploy_error) toast(`${what}, but the deploy failed: ${r.deploy_error}`, { kind: "bad", timeout: 12000 });
      else toast(`${what}. Deployed.`);
      await paint(); onChange?.();
    } catch (e) { fail(e); }
  });
  const noKey = s.vault ? null : h("div", { class: "form-error" }, `Saving variables is not set up on this server: ${s.vault_problem || "SECRETS_MASTER_KEY is missing."} The person who runs this server must set it (Admin > Maintenance can make one), then redeploy the platform.`);
  return h("div", null,
    h("h4", { style: { margin: "18px 0 4px" } }, "Environment variables"),
    h("p", { class: "muted", style: { marginBottom: "8px", maxWidth: "62ch" } }, "Settings and keys your app reads, for example os.environ[\"STRIPE_KEY\"]. They are encrypted before they are stored, never shown again and never put in your files. Names use CAPITAL_LETTERS."),
    noKey,
    h("div", { class: "btn-row", style: { display: "flex", gap: "8px", margin: "8px 0" }, role: "tablist" }, tabBox, tabFile),
    boxPane, filePane, loaded,
    h("div", { style: { marginTop: "12px" } }, deploy),
    h("p", { class: "faint", style: { margin: "6px 0 0", fontSize: "13px" } }, saved.length ? `${saved.length} saved. Last change ${timeAgo(Math.max(...(s.secrets || []).map((k) => k.updated_at || 0)))}.` : "Nothing saved yet."));
}
