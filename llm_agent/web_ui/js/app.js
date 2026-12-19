import { api, ApiError, onUnauthorized } from "./api.js";
import { h, icon, brandMark, toast, confirmDialog, timeAgo } from "./dom.js";
import { ChatView, newSessionId } from "./chat.js";
import { RunPanel } from "./trace.js";
import { FilesView, MemoryView, KnowledgeView } from "./views.js";
import { AdminView } from "./admin.js";
import { openPreview } from "./preview.js";
import { BuildView, ManageView } from "./apps.js";
import { handoff } from "./kits.js";
import { ReviewView } from "./review.js";
import { ProfileView, SubscriptionView } from "./account.js";
import { homeView } from "./home.js";

const root = document.getElementById("app");
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
};

let state = { user: null, config: null, site: null };
let shell = null;
let appInstance = null;       // the workbench is built once per sign-in and re-entered from the Home page
const brandName = () => (state.site && state.site.brand.name) || "Crossplatai";

// ---------------------------------------------------------------------------------------- boot
async function boot() {
  try { state = await api("/api/bootstrap"); }
  catch (e) { root.replaceChildren(h("div", { class: "page" }, h("h2", null, "Can't reach the server"), h("p", { class: "lede" }, e.message),
    h("button", { class: "btn primary", onclick: boot }, "Try again"))); return; }
  window.addEventListener("hashchange", route);
  route();
}

const APP_HASH = /^#\/(chat|files|build|manage|memory|knowledge|admin|review|profile|subscription)(\/|$)/;
// Which screen the address asks for: the workbench (needs an account), the sign-in page, or the public Home page and its pages.
function route() {
  const hash = location.hash;
  const paid = new URLSearchParams(location.search).get("razorpay_payment_link_id");
  if (APP_HASH.test(hash) || paid) return state.user ? enterApp() : showAuth("app");
  if (hash === "#/login") return state.user ? showHome(null) : showAuth("home");
  const m = hash.match(/^#\/page\/([a-z0-9-]+)$/);
  showHome(m ? m[1] : null);
}

function showHome(page) {
  shell = null;
  document.body.classList.remove("rail-open");
  const toggleTheme = () => { const dark = document.documentElement.dataset.theme === "dark" || (!document.documentElement.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.dataset.theme = dark ? "light" : "dark"; store.set("workbench.theme", dark ? "light" : "dark"); };
  root.replaceChildren(homeView({ site: state.site, user: state.user, page, onTheme: toggleTheme, onSignIn: () => { location.hash = "#/login"; },
    onSignOut: async () => { try { await api("/api/auth/logout", { method: "POST" }); } catch { /* ignore */ } state.user = null; appInstance = null; location.hash = "#/home"; route(); } }));
  window.scrollTo(0, 0);
}

onUnauthorized(() => { if (state.user) { state.user = null; appInstance = null; toast("You were signed out. Please sign in again.", { kind: "bad" }); showAuth("app"); } });

// ---------------------------------------------------------------------------------------- auth
function showAuth(next = "home") {
  shell = null;
  document.title = "Sign in · " + brandName();
  let mode = state.config.allow_registration ? "register" : "login";
  const render = () => {
    const err = h("div", { class: "form-error", hidden: true });
    const user = h("input", { id: "au", type: "text", autocomplete: "username", required: "", maxlength: "32", autocapitalize: "none", spellcheck: "false" });
    const pass = h("input", { id: "ap", type: "password", autocomplete: mode === "login" ? "current-password" : "new-password", required: "", minlength: mode === "login" ? null : "8" });
    const btn = h("button", { class: "btn primary", type: "submit", style: { width: "100%" } }, mode === "login" ? "Sign in" : "Create account");
    const submit = async (e) => {
      e.preventDefault(); err.hidden = true; btn.disabled = true;
      try {
        const r = await api(`/api/auth/${mode}`, { method: "POST", body: { username: user.value.trim(), password: pass.value } });
        state.user = r.user;
        if (next === "app") enterApp(); else { history.replaceState(null, "", "#/home"); showHome(null); }
      } catch (x) { err.hidden = false; err.textContent = x.message; btn.disabled = false; }
    };
    const form = h("form", { onsubmit: submit },
      h("h2", null, mode === "login" ? "Welcome back" : "Create your account"),
      h("p", { class: "muted", style: { marginBottom: "20px" } }, mode === "login" ? "Sign in to continue." : "Pick a username and a password of at least 8 characters."),
      err,
      h("div", { class: "field" }, h("label", { for: "au" }, "Username"), user, mode === "register" ? h("span", { class: "help" }, "3 to 32 letters, numbers, dots, dashes or underscores.") : null),
      h("div", { class: "field" }, h("label", { for: "ap" }, "Password"), pass),
      btn,
      state.config.allow_registration ? h("p", { class: "switch" }, mode === "login" ? "New here? " : "Already have an account? ",
        h("button", { type: "button", class: "btn quiet small", onclick: () => { mode = mode === "login" ? "register" : "login"; render(); } }, mode === "login" ? "Create an account" : "Sign in")) : null);
    root.replaceChildren(h("div", { class: "auth" },
      h("div", { class: "auth-story" }, h("a", { class: "brand", href: "#/home", style: { padding: 0, color: "var(--accent)", textDecoration: "none" } }, brandMark(), h("span", { style: { color: "var(--ink)" } }, brandName())),
        h("h1", null, next === "app" ? "Sign in to start building." : "Give it a task. Watch it work."),
        h("p", null, "An assistant that plans, hands parts of the job to worker agents, writes files and tells you honestly what it did. Every step is visible while it happens."),
        h("p", { class: "auth-mini muted" }, "Your chats, files and memories are private to your account."),
        h("p", { class: "auth-mini muted" }, "For safety, what you ask the assistant and any blocked commands are recorded and summarised for the administrator, who can act on misuse.")),
      h("div", { class: "auth-form" }, form, h("a", { class: "btn quiet small back-home", href: "#/home" }, "← Back to Home"))));
    user.focus();
  };
  render();
}

// ---------------------------------------------------------------------------------------- app shell
const VIEWS = { chat: "Chat", files: "Files", build: "Build app", manage: "Manage app", memory: "Memory", knowledge: "Knowledge base", admin: "Admin", review: "Review", profile: "Profile", subscription: "Subscription" };

function enterApp() {
  if (appInstance) { root.replaceChildren(appInstance.el); document.body.classList.remove("rail-open"); document.title = brandName(); appInstance.enter(); return; }
  buildApp();
}

function buildApp() {
  const isAdmin = state.user.role === "admin";
  const canReview = isAdmin || !!state.user.manager;
  const panel = new RunPanel(state.config.limits, (path) => go("files", path));
  const files = new FilesView(), memory = new MemoryView(), knowledge = new KnowledgeView({ isAdmin });
  const manage = new ManageView({ onBuild: () => go("build"), askAssistant: async (sid, text) => {      // back to the chat that built the app (else the current chat)
    const saved = (id) => id && sessions.some((s) => s.id === id);       // the chat that built the app, else the one open, else the last one used, else the newest
    const target = [sid, chat.sid, store.get("workbench.session"), sessions[0] && sessions[0].id].find(saved) || chat.sid || newSessionId();
    if (target !== chat.sid || current !== "chat") await openChat(target, !saved(target) && target !== chat.sid);
    if (chat.running) { toast("The assistant is still working in that chat. Open admin again when it has finished.", { kind: "bad", timeout: 8000 }); return; }
    chat.input.value = text; chat.submit();
  } });
  const build = new BuildView({ onManage: (id) => { manage.prefill(id); go("manage"); } });
  const profile = new ProfileView(), subscription = new SubscriptionView();
  const admin = isAdmin ? new AdminView({ onSaved: refreshConfig }) : null;
  const review = canReview ? new ReviewView() : null;
  const chat = new ChatView({ config: state.config, panel, onSessions: () => loadSessions(), onRunning: (sid, on) => { if (on) running.add(sid); else running.delete(sid); renderSessions(); }, openSession: (sid) => openChat(sid) });
  let sessions = [], running = new Set(), current = "chat", newFiles = 0;
  chat.filesTouched = () => { if (current !== "files") { newFiles++; renderNav(); } };

  const sessionsEl = h("div", { class: "sessions", "aria-label": "Chats" });
  const navEl = h("nav", { "aria-label": "Sections" });
  const bannerEl = h("div");
  const titleEl = h("h1");
  const viewEl = h("div", { class: "view" });
  const mainEl = h("div", { class: "main" }, h("div", { class: "topbar" },
    h("button", { class: "icon-btn menu-btn", "aria-label": "Open menu", onclick: () => document.body.classList.toggle("rail-open") }, icon("menu")), titleEl), bannerEl, viewEl);
  const shellEl = h("div", { class: "shell" });

  // account footer: the name opens a small menu with Profile, Subscription and Logout
  const themeBtn = h("button", { class: "icon-btn", title: "Switch light / dark", "aria-label": "Switch light or dark theme", onclick: (e) => { e.stopPropagation(); toggleTheme(); } }, icon("moon"));
  const menuEl = h("div", { class: "account-menu", role: "menu", hidden: true, onclick: (e) => e.stopPropagation() },
    h("button", { role: "menuitem", onclick: () => go("profile") }, icon("user"), "Profile"),
    h("button", { role: "menuitem", onclick: () => go("subscription") }, icon("package"), "Subscription"),
    h("button", { role: "menuitem", onclick: signOut }, icon("logout"), "Logout"));
  const account = h("div", { class: "account clickable", role: "button", tabindex: "0", "aria-haspopup": "menu", "aria-label": "Account menu",
    onclick: () => { menuEl.hidden = !menuEl.hidden; }, onkeydown: (e) => { if (e.key === "Enter") menuEl.hidden = !menuEl.hidden; if (e.key === "Escape") menuEl.hidden = true; } },
    menuEl, h("span", { class: "avatar" }, state.user.user_id[0].toUpperCase()),
    h("div", { class: "who" }, h("b", null, state.user.user_id), h("span", null, isAdmin ? "Administrator" : (state.user.manager ? "Manager" : "Member"))), themeBtn);
  document.addEventListener("click", (e) => { if (!account.contains(e.target)) menuEl.hidden = true; });

  async function signOut() {
    menuEl.hidden = true;
    if (running.size && !(await confirmDialog("Sign out?", "A task is still running. It will keep going, but you won't see it until you sign back in.", "Sign out"))) return;
    chat.detach(); try { await api("/api/auth/logout", { method: "POST" }); } catch { /* ignore */ }
    state.user = null; appInstance = null; history.replaceState(null, "", "#/home"); showHome(null);
  }

  const rail = h("aside", { class: "rail" },
    h("div", { class: "brand", style: { color: "var(--accent)" } }, brandMark(), h("a", { href: "#/home", title: "Back to the Home page", style: { color: "var(--ink)", textDecoration: "none" } }, brandName())),
    h("button", { class: "btn new-chat", onclick: () => openChat(newSessionId(), true) }, icon("plus"), "New chat"),
    sessionsEl, navEl, account);

  shellEl.append(rail, mainEl, panel.el);
  root.replaceChildren(shellEl);
  document.body.classList.remove("rail-open");
  document.body.addEventListener("click", (e) => { if (e.target === document.body) document.body.classList.remove("rail-open"); });

  function toggleTheme() {
    const dark = document.documentElement.dataset.theme === "dark" || (!document.documentElement.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
    const next = dark ? "light" : "dark";
    document.documentElement.dataset.theme = next; store.set("workbench.theme", next);
  }

  // ---- sessions
  async function loadSessions() {
    try { const d = await api("/api/sessions"); sessions = d.sessions; running = new Set((d.active_runs || []).map((r) => r.session_id)); } catch { /* keep old list */ }
    renderSessions();
  }
  setInterval(() => { if (running.size && !document.hidden) loadSessions(); }, 6000);       // a chat working in the background shows when it is done
  function renderSessions() {
    const list = [...sessions];
    if (chat.sid && !list.some((s) => s.id === chat.sid)) list.unshift({ id: chat.sid, title: "New chat", updated_at: Date.now() / 1000, messages: 0, draft: true });
    sessionsEl.replaceChildren(list.length ? h("h3", null, "Recent chats") : h("p", { class: "faint", style: { padding: "10px" } }, "Your chats will appear here."),
      ...list.map((s) => h("div", { class: "session", "aria-current": String(s.id === chat.sid && current === "chat"), role: "button", tabindex: "0",
        onclick: () => openChat(s.id), onkeydown: (e) => { if (e.key === "Enter") openChat(s.id); } },
        running.has(s.id) ? h("span", { class: "dot running", title: "A task is running here" }) : null,
        h("span", { class: "title", title: s.title }, s.title),
        h("button", { class: "icon-btn del", title: "Delete chat", "aria-label": `Delete chat ${s.title}`, onclick: async (e) => {
          e.stopPropagation();
          if (running.has(s.id)) { toast("Stop the running task first.", { kind: "bad" }); return; }
          if (s.draft) { openChat(newSessionId(), true); return; }
          if (!(await confirmDialog("Delete this chat?", "The messages are removed for good. Files and memories stay.", "Delete", true))) return;
          try { await api(`/api/sessions/${s.id}`, { method: "DELETE" }); } catch (x) { toast(x.message, { kind: "bad" }); return; }
          if (s.id === chat.sid) openChat(newSessionId(), true); else loadSessions();
        } }, icon("trash")))));
  }

  async function openChat(sid, fresh = false) {
    handoff.session = sid;
    current = "chat"; store.set("workbench.session", sid);
    history.replaceState(null, "", "#/chat/" + sid);
    await chat.open(sid, { fresh }); render(); loadSessions();
    document.body.classList.remove("rail-open");
  }

  // ---- navigation
  // The menu is grouped; each group opens and closes, and the group holding the current screen is always open.
  const GROUPS = [
    ["Build", [["preview", "play", "Preview app"], ["files", "folder", "Files"], ["build", "package", "Build app"], ["manage", "wrench", "Manage app"]]],
    ["Knowledge", [["memory", "brain", "Memory"], ["knowledge", "book", "Knowledge base"]]],
    ...(canReview ? [["System", [...(isAdmin ? [["admin", "sliders", "Admin"]] : []), ["review", "check", "Review"]]]] : []),
  ];
  const closedGroups = new Set((() => { try { return JSON.parse(store.get("workbench.navClosed") || "[]"); } catch { return []; } })());

  function renderNav() {
    navEl.replaceChildren(...GROUPS.map(([name, items]) => {
      const holdsCurrent = items.some(([id]) => id === current);
      const open = holdsCurrent || !closedGroups.has(name);
      const list = h("div", { class: "nav-list", hidden: !open }, ...items.map(([id, ic, label]) =>
        h("button", { class: "nav-item", "aria-current": current === id ? "page" : "false", onclick: () => (id === "preview" ? openPreview(undefined, { sessionId: () => chat.sid || "default", onBuild: () => { build.mode = "kit"; go("build"); } }) : go(id)) },
          icon(ic), label, id === "files" && newFiles ? h("span", { class: "badge", title: "Files written since you last looked" }, String(newFiles)) : null)));
      const head = h("button", { class: "nav-group", "aria-expanded": String(open), onclick: () => {
        if (closedGroups.has(name)) closedGroups.delete(name); else closedGroups.add(name);
        store.set("workbench.navClosed", JSON.stringify([...closedGroups])); renderNav();
      } }, icon("chevron"), name);
      return h("div", { class: "nav-block" }, head, list);
    }));
  }

  function go(view, arg) {
    if (view === "chat") return openChat(chat.sid || newSessionId(), !chat.sid);
    current = view; menuEl.hidden = true; document.body.classList.remove("rail-open");
    history.replaceState(null, "", "#/" + view);
    if (view === "files") { newFiles = 0; files.load(arg); }
    if (view === "build") build.load();
    if (view === "manage") manage.load();
    if (view === "memory") memory.load();
    if (view === "knowledge") knowledge.load();
    if (view === "admin") admin.load();
    if (view === "review") review.load();
    if (view === "profile") profile.load();
    if (view === "subscription") subscription.load();
    render();
  }

  function render() {
    titleEl.textContent = current === "chat" ? "Chat" : VIEWS[current];
    const node = { chat: chat.el, files: files.el, build: build.el, manage: manage.el, memory: memory.el, knowledge: knowledge.el, admin: admin?.el, review: review?.el, profile: profile.el, subscription: subscription.el }[current];
    viewEl.replaceChildren(node);
    viewEl.style.overflow = current === "chat" ? "hidden" : "auto";
    shellEl.classList.toggle("no-panel", current !== "chat");
    panel.el.hidden = current !== "chat";
    renderNav(); renderSessions(); renderBanner();
  }

  function renderBanner() {
    bannerEl.replaceChildren();
    if (state.config.llm_ready) return;
    bannerEl.append(h("div", { class: "banner" }, icon("alert"), isAdmin ? "No model is connected yet, so the assistant can't answer." : "The assistant isn't set up yet. Ask your administrator to connect a model.",
      isAdmin ? h("button", { class: "btn small", onclick: () => go("admin") }, "Connect a model") : null));
  }

  async function refreshConfig() {
    try { state = { ...state, ...(await api("/api/bootstrap")) }; } catch { return; }
    chat.config = state.config; panel.limits = state.config.limits; panel.render(); renderBanner();
  }

  // ---- start (runs each time the workbench is opened from the Home page)
  async function enter() {
    renderNav();
    await loadSessions();
    const back = new URLSearchParams(location.search).get("razorpay_payment_link_id");   // Razorpay sends people back here after paying
    if (back) {
      history.replaceState(null, "", location.pathname);
      await chat.open(newSessionId(), { fresh: true }); go("subscription"); await subscription.confirm(back); return;
    }
    const m = location.hash.match(/^#\/(chat\/([\w-]+)|files|build|manage|review|memory|knowledge|admin|profile|subscription)$/);
    if (m && ["profile", "subscription"].includes(m[1])) { await chat.open(newSessionId(), { fresh: true }); go(m[1]); return; }
    if (m && ["files", "build", "manage", "memory", "knowledge"].includes(m[1]) || (m && m[1] === "review" && canReview) || (m && m[1] === "admin" && isAdmin)) { await chat.open(newSessionId(), { fresh: true }); go(m[1]); return; }
    const sid = (m && m[2]) || store.get("workbench.session");
    if (sid && sessions.some((s) => s.id === sid)) openChat(sid); else openChat(newSessionId(), true);
  }

  appInstance = { el: shellEl, enter };
  document.title = brandName();
  enter();
}

boot();
