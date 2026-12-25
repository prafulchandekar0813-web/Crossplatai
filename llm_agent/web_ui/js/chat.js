import { api, sse, ApiError } from "./api.js";
import { h, icon, clear, copyText, toast, plural, fmtDuration } from "./dom.js";
import { renderMarkdown } from "./md.js";
import { Trace } from "./trace.js";
import { openPreview } from "./preview.js";

const EXAMPLES = [
  ["Build an app for my business", "Describe it in a sentence: a shop, bookings, a menu, a portfolio. It builds the app, checks it, and gives you an admin page to manage it.",
    "Build an app for my café, Bean & Leaf: a menu with photos and prices, a cart, pickup time slots, and an admin where I can change the menu and see orders."],
  ["Build a booking or membership app", "Customers sign in, book or subscribe, and you manage people and plans from the admin.",
    "Build a booking app for a hair salon: services with prices, choose a stylist and a time, customers can sign in, and an owner admin to manage bookings, staff and coupons."],
  ["Fix or change an app I already built", "Tell it what is wrong or what to add. It reads your files, changes only what is needed and checks the result.",
    "Look at the app in my workspace and tell me what is broken or missing, then fix it."],
];

export const newSessionId = () => (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "").slice(0, 16) : Math.random().toString(16).slice(2, 18).padEnd(16, "0"));

export class ChatView {
  constructor({ config, panel, onSessions, onRunning, openSession }) {
    Object.assign(this, { config, panel, onSessions, onRunning, openSession });
    this.sid = null; this.running = false; this.runId = null; this.trace = null; this.abort = null; this.stick = true; this.token = 0;

    this.list = h("div", { class: "chat-inner" });
    this.scroller = h("div", { class: "chat-scroll", onscroll: () => { const s = this.scroller; this.stick = s.scrollTop + s.clientHeight >= s.scrollHeight - 90; } }, this.list);
    this.notice = h("div", { class: "composer-hint", hidden: true });
    this.input = h("textarea", { rows: "1", placeholder: "Describe a task, or ask a question", "aria-label": "Message", maxlength: String(config.max_prompt_chars),
      oninput: () => this.autosize(), onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.submit(); } } });
    this.sendBtn = h("button", { class: "btn primary", onclick: () => (this.running ? this.stop() : this.submit()) });
    this.counter = h("span");
    this.el = h("div", { class: "chat" }, this.scroller,
      h("div", { class: "composer-wrap" },
        h("div", { class: "composer" }, this.input, this.sendBtn),
        this.notice,
        h("div", { class: "composer-hint" }, h("span", null, "Press Enter to send, Shift+Enter for a new line."), this.counter)));
    this.syncComposer();
  }

  // ---- composer ------------------------------------------------------------------------------------
  autosize() {
    this.input.style.height = "auto";
    this.input.style.height = Math.min(this.input.scrollHeight, 220) + "px";
    const left = this.config.max_prompt_chars - this.input.value.length;
    this.counter.textContent = left < this.config.max_prompt_chars * 0.15 ? `${left} characters left` : "";
  }

  syncComposer(stopping = false) {
    this.sendBtn.replaceChildren(this.running ? icon("stop") : icon("send"), this.running ? (stopping ? "Stopping…" : "Stop") : "Send");
    this.sendBtn.disabled = stopping;
    this.sendBtn.setAttribute("aria-label", this.running ? "Stop the running task" : "Send message");
  }

  setNotice(node) { this.notice.hidden = !node; this.notice.replaceChildren(...(node ? [node] : [])); }

  fill(text) { this.input.value = text; this.autosize(); this.input.focus(); }

  scrollEnd(force = false) { if (force || this.stick) requestAnimationFrame(() => { this.scroller.scrollTop = this.scroller.scrollHeight; }); }

  // ---- rendering messages ----------------------------------------------------------------------------
  empty() {
    const ex = EXAMPLES.map(([title, sub, prompt]) => h("button", { class: "example", onclick: () => this.fill(prompt) }, h("div", null, h("b", null, title), h("span", null, sub))));
    return h("div", { class: "empty" },
      h("h2", null, "What should we work on?"),
      h("p", null, "Give the assistant a task. For bigger jobs it makes a plan, shares the work with worker agents and writes files for you, and you can follow each step as it happens."),
      h("div", { class: "examples" }, ...ex),
      h("div", { class: "how" },
        h("p", null, h("b", null, "Every step is visible. "), "Tool calls appear under your message while the assistant works. Click one to see exactly what it sent and received."),
        h("p", null, h("b", null, "Your files stay yours. "), "Anything written lands in Files, in a folder only you can see."),
        h("p", null, h("b", null, "It stops itself. "), "Limits on rounds, tool calls and time end a stuck task and still give you a summary.")));
  }

  addUser(text, id = 0) {
    const edit = h("button", { class: "btn quiet small turn-edit", title: "Edit this message and send it again", onclick: () => this.edit(wrap, id) }, "Edit");
    const wrap = h("div", { class: "turn-user-wrap" }, h("div", { class: "turn-user" }, text), edit);
    this.list.append(wrap); this.scrollEnd(true); return wrap;
  }

  // Edit a message: the chat goes back to just before it (that message and every answer after it are removed) and its text returns to the box.
  async edit(wrap, id) {
    if (this.running) { toast("Wait for the task to finish, or stop it first.", { kind: "bad" }); return; }
    try {
      const { text } = await api(`/api/sessions/${this.sid}/rewind`, { method: "POST", body: { message_id: id || 0 } });
      while (wrap.nextSibling) wrap.nextSibling.remove();
      wrap.remove();
      if (!this.list.children.length) this.list.append(this.empty());
      this.fill(text); this.onSessions();
      toast("Back in the box. Change it and send. Files already written stay in Files.");
    } catch (e) { toast(e.message, { kind: "bad" }); }
  }

  // The free plan's cool-down: say how long, count down, and turn Send-again into a Continue button when it ends.
  cooldown(seconds, text) {
    const end = Date.now() + seconds * 1000;
    const label = h("span");
    const btn = h("button", { class: "btn primary small", disabled: "", onclick: () => { clearInterval(timer); this.setNotice(null); this.input.value = text || "Continue"; this.autosize(); this.submit(); } }, "Continue");
    const tick = () => {
      const left = end - Date.now();
      if (left <= 0) { clearInterval(timer); label.textContent = "Your chat is available again. "; btn.disabled = false; return; }
      label.textContent = `You have used today's free tokens. Chat is available again in ${fmtDuration(left)}. `;
    };
    clearInterval(this.coolTimer);
    const timer = this.coolTimer = setInterval(tick, 1000); tick();
    this.setNotice(h("span", null, label, btn));
  }

  answerNode(content, status) {
    const cls = status === "error" ? "error" : status === "cancelled" ? "cancelled" : "";
    const el = h("div", { class: "answer " + cls });
    if (status === "error" || status === "cancelled") el.textContent = content; else el.append(renderMarkdown(content));
    return el;
  }

  answerTools(content, files = []) {
    const page = [...files].sort((a, b) => a.length - b.length).find((f) => /(^|\/)index\.html?$/i.test(f)) || files.find((f) => /\.html?$/i.test(f));
    return h("div", { class: "answer-tools" },
      page ? h("button", { class: "btn small primary", onclick: () => openPreview(page) }, icon("play"), "Preview app") : null,
      h("button", { class: "btn quiet small", onclick: async () => toast((await copyText(content)) ? "Copied answer" : "Could not copy") }, icon("copy"), "Copy"));
  }

  addAssistant(m) {
    const turn = h("div", { class: "turn-ai" });
    if (m.run_id) {
      const stub = h("button", { class: "btn quiet small", style: { justifySelf: "start" } }, icon("eye"), "Show what happened");
      stub.addEventListener("click", async () => {
        stub.disabled = true;
        try {
          const { run } = await api(`/api/runs/${m.run_id}`);
          const t = new Trace({ open: true, onFile: () => {} });
          t.replay(run.events);
          stub.replaceWith(t.el);
        } catch (e) { stub.disabled = false; toast(e.message, { kind: "bad" }); }
      });
      turn.append(stub);
    }
    turn.append(this.answerNode(m.content, m.status), ...(m.status === "ok" ? [this.answerTools(m.content)] : []));
    this.list.append(turn);
  }

  liveTurn() {
    const turn = h("div", { class: "turn-ai" });
    const answerSlot = h("div");
    this.trace = new Trace({
      open: true, onGrow: () => this.scrollEnd(),
      onChange: (t) => this.panel.render(),
      onFinal: (ev) => {
        const ok = ev.status === "completed" || ev.status === "partial";
        answerSlot.replaceWith(this.answerNode(ev.content, ok ? "ok" : ev.status === "cancelled" ? "cancelled" : "error"));
        if (ok) turn.append(this.answerTools(ev.content, [...this.trace.stats.files]));
        this.scrollEnd();
      },
    });
    turn.append(this.trace.el, answerSlot);
    this.list.append(turn);
    this.panel.show(this.trace);
    this.scrollEnd(true);
    return turn;
  }

  // ---- sessions --------------------------------------------------------------------------------------
  detach() {
    this.token++;
    if (this.abort) this.abort.abort();
    this.abort = null;
    this.trace?.dispose();
    this.trace = null; this.runId = null; this.running = false;
    this.syncComposer();
  }

  async open(sid, { fresh = false } = {}) {
    this.detach();
    this.sid = sid;
    clear(this.list);
    this.setNotice(null);
    this.panel.show(null);
    let data = { messages: [], active_run: null };
    if (!fresh) {
      try { data = await api(`/api/sessions/${sid}/messages`); }
      catch (e) { this.list.append(h("div", { class: "answer error" }, e.message)); return; }
    }
    for (const m of data.messages) (m.role === "user" ? this.addUser(m.content, m.id) : this.addAssistant(m));
    if (!data.messages.length && !data.active_run) this.list.append(this.empty());
    this.stick = true; this.scrollEnd(true);
    clearInterval(this.coolTimer);
    api("/api/account").then(({ plan }) => { const s = plan?.limits?.cooldown_seconds; if (s > 0 && !this.running && this.sid === sid) this.cooldown(s, "Continue"); }).catch(() => {});
    if (data.active_run) this.attach(data.active_run);
    else this.checkOtherRun();
  }

  async checkOtherRun() {
    try {
      const { active_runs = [], max_runs = 1 } = await api("/api/sessions");
      const others = active_runs.filter((r) => r.session_id !== this.sid);
      if (others.length) {
        this.setNotice(h("span", null, others.length === 1 ? "Another chat is still working. " : `${others.length} other chats are still working. `,
          h("button", { class: "btn quiet small", onclick: () => this.openSession(others[0].session_id) }, "Open it"),
          others.length >= max_runs ? " You can't start another until one finishes." : ""));
      }
    } catch { /* not important */ }
  }

  // ---- running tasks ---------------------------------------------------------------------------------
  async submit() {
    const text = this.input.value.trim();
    if (!text || this.running) return;
    this.list.querySelector(".empty")?.remove();
    this.input.value = ""; this.autosize();
    this.addUser(text);
    const turn = this.liveTurn();
    this.running = true; this.syncComposer(); this.onRunning(this.sid, true);
    const my = ++this.token;
    this.abort = new AbortController();
    let started = false;
    try {
      await this.consume(sse(`/api/sessions/${this.sid}/chat`, { method: "POST", body: { prompt: text }, signal: this.abort.signal }), my, () => { started = true; });
    } catch (e) {
      if (e.name === "AbortError" || my !== this.token) return;
      if (!started) {  // the server refused the task: show why and give the text back
        this.trace?.dispose(); this.trace = null; this.panel.show(null);
        turn.replaceChildren(this.answerNode(e.message, "error"));
        if (e instanceof ApiError && e.status === 429 && e.data?.retry_after) this.cooldown(e.data.retry_after, text);
        else { this.input.value = text; this.autosize(); }
        this.running = false; this.syncComposer(); this.onRunning(this.sid, false);
        return;
      }
      await this.reattach(my);
    }
    this.finishRun(my);
  }

  async attach(run) {
    this.liveTurn();
    this.running = true; this.runId = run.id || run; this.syncComposer(); this.onRunning(this.sid, true);
    const my = ++this.token;
    this.abort = new AbortController();
    this.lastSeq = -1;
    try { await this.consume(sse(`/api/runs/${this.runId}/events?after=-1`, { signal: this.abort.signal }), my); }
    catch (e) { if (e.name === "AbortError" || my !== this.token) return; await this.reattach(my); }
    this.finishRun(my);
  }

  async consume(stream, my, onStart) {
    for await (const ev of stream) {
      if (my !== this.token) return;
      onStart?.();
      this.lastSeq = ev.seq;
      if (ev.type === "run_started") this.runId = ev.run_id;
      if (ev.type === "file_changed") this.noteFile(ev.path);
      this.trace?.apply(ev);
      if (ev.type === "run_finished") this.sawFinish = true;
    }
  }

  /** Network dropped mid-task: the server keeps working, so keep trying to pick the event stream back up. */
  async reattach(my) {
    this.setNotice(h("span", null, "Connection lost. Trying to reconnect; the task keeps running on the server."));
    for (let i = 0; i < 8 && my === this.token; i++) {
      await new Promise((r) => setTimeout(r, 1500));
      try {
        this.abort = new AbortController();
        this.sawFinish = false;
        await this.consume(sse(`/api/runs/${this.runId}/events?after=${this.lastSeq ?? -1}`, { signal: this.abort.signal }), my);
        if (this.sawFinish) { this.setNotice(null); return; }
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) break;
      }
    }
    if (my === this.token) { this.setNotice(null); toast("Lost the connection to the server. Reload the page to see the result.", { kind: "bad" }); }
  }

  finishRun(my) {
    if (my !== this.token) return;
    this.running = false; this.abort = null; this.syncComposer(); this.onRunning(this.sid, false); this.setNotice(null);
    this.onSessions();
    this.panel.render();
  }

  noteFile(path) { this.filesTouched?.(path); }

  async stop() {
    if (!this.runId) return;
    this.syncComposer(true);
    try { await api(`/api/runs/${this.runId}/cancel`, { method: "POST" }); }
    catch (e) { toast(e.message, { kind: "bad" }); this.syncComposer(false); }
  }
}
