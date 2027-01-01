import { api, ApiError } from "./api.js";
import { h, icon, fmtBytes, timeAgo, plural, toast, confirmDialog } from "./dom.js";
import { siteTab } from "./site_admin.js";

const TABS = [["model", "Model"], ["site", "Home page"], ["limits", "Limits"], ["sources", "Trusted sources"], ["prompt", "Instructions"], ["search", "Web search"], ["quality", "Quality"], ["signin", "Sign-in"], ["users", "Users"], ["repos", "Repo library"], ["reports", "Reports"], ["sysreport", "System report"], ["security", "Security"], ["maint", "Maintenance"]];

const F = (path, label, type, help, extra = {}) => ({ path, label, type, help, ...extra });
const MODEL_FIELDS = [
  F("openai.base_url", "Model server URL", "text", "Any OpenAI-compatible server, usually ending in /v1. For example http://localhost:30000/v1 (SGLang), http://localhost:11434/v1 (Ollama) or https://openrouter.ai/api/v1.", { placeholder: "http://localhost:30000/v1" }),
  F("openai.model", "Model name", "text", "Exactly as the server expects it."),
  F("openai.api_key", "API key", "password", "Leave empty to keep the saved key. Local servers usually need none.", { placeholder: "Saved keys are never shown" }),
  F("openai.temperature", "Temperature", "number", "Lower is steadier. 0.2 to 0.4 works best when the assistant uses tools.", { min: 0, max: 2, step: 0.1 }),
  F("openai.max_tokens", "Longest reply (tokens)", "number", "Large enough to write whole files: 16000 to 32000 is plenty. It has to fit in the model's context together with the conversation, so a very high value (80000) leaves little room.", { min: 64, step: 256 }),
  F("openai.timeout_seconds", "Wait for the model (seconds)", "number", "How long one model call may take.", { min: 5 }),
  F("openai.max_retries", "Retries after a temporary error", "number", "For busy or rate-limited servers.", { min: 0, max: 6 }),
  F("openai.retry_without_tools", "If the server rejects tools, carry on as plain chat", "bool", "The user is warned when this happens."),
  F("openai.extra_params", "Extra model parameters (JSON)", "textarea", "Added to every request, for settings your model supports. Examples: {\"top_p\": 0.9}, {\"frequency_penalty\": 0.2}, {\"reasoning_effort\": \"low\"}, {\"chat_template_kwargs\": {\"enable_thinking\": false}}. Not allowed: model, messages, tools, stream. Invalid JSON is refused when you save.", { placeholder: "{}" }),
  F("openai.vision", "The model can look at pictures (vision model)", "bool", "Turn on for a vision model such as Nemotron VL: the assistant is then sent screenshots of the app to check how it looks."),
];
const LIMIT_GROUPS = [
  ["Each task", [
    F("circuit_breaker.max_total_turns", "Reasoning rounds per agent", "number", "How many times one agent may call the model.", { min: 1 }),
    F("circuit_breaker.max_tool_calls", "Tool calls per agent", "number", "", { min: 1 }),
    F("circuit_breaker.max_consecutive_duplicates", "Identical calls before it counts as a loop", "number", "Catches an agent that repeats itself.", { min: 2 }),
    F("circuit_breaker.max_loop_recoveries", "Times per task a loop is answered with help before it stops", "number", "When the assistant repeats a read or a patch, it first gets the next part or a clear note and carries on. 0 stops it at once. A loop that survives this stops the task, or uses a checkpoint if one is left.", { min: 0, max: 20 }),
    F("circuit_breaker.max_consecutive_failures", "Failed calls in a row before stopping", "number", "", { min: 1 }),
    F("circuit_breaker.enable_loop_fingerprinting", "Detect repeated tool calls", "bool", ""),
    F("circuit_breaker.max_delegations", "Workers per task", "number", "0 turns delegation off.", { min: 0 }),
    F("max_subagents_per_user", "Workers running at the same time", "number", "", { min: 1 }),
    F("circuit_breaker.max_run_seconds", "Time limit per task (seconds)", "number", "Waiting for a busy model counts too.", { min: 10 }),
    F("circuit_breaker.max_checkpoints", "Times the round and tool limits may be renewed", "number", "When an agent is making progress and runs out of rounds or tool calls, it saves a checkpoint and carries on this many times. 0 stops at the first limit.", { min: 0 }),
    F("circuit_breaker.max_wait_seconds", "Longest wait for a busy or rate-limited model (seconds)", "number", "The task waits and tries again instead of stopping.", { min: 0 }),
    F("circuit_breaker.max_task_tokens", "Token budget per task", "number", "Prompt and reply tokens together; 0 means no ceiling.", { min: 0 }),
    F("circuit_breaker.finish_gate", "Make the assistant check its changes before it says it is done", "bool", "Recommended. If it changed files and has not checked them (or the last check found problems), it is sent back to verify, at most twice."),
    F("circuit_breaker.tool_timeout_seconds", "Time limit per tool call (seconds)", "number", "", { min: 1 }),
    F("developer_mode", "Developer mode: the assistant plans and builds like a software developer", "bool", "Before a bigger build it writes a short design note (the options with their pros and cons, what it chose, the risks), keeps coupons, plans, prices and roles as data you manage in the admin, and re-checks its own work. Turn it off to go back to the strict step-by-step rules. Takes effect on the next task.", {}),
    F("max_runs_per_user", "Chats one user can have working at the same time", "number", "One task per chat. Counts against the server-wide limit below; a task above that limit waits in a queue.", { min: 1, max: 10 }),
    F("max_concurrent_runs", "Tasks running at once across all users", "number", "Takes effect after a restart.", { min: 1 }),
  ]],
  ["Context window", [
    F("context.max_context_tokens", "Model context size (tokens)", "number", "Set this to what your model supports. A small value makes the assistant forget what it read and read it again, which wastes the task budget. Large models: 100000 or more.", { min: 512 }),
    F("context.summary_trigger_tokens", "Start shrinking context at (tokens)", "number", "Older chat is summarised and old tool output is dropped past this point. Keep it below the context size, at about three quarters of it.", { min: 256 }),
    F("context.sliding_window_messages", "Recent messages always kept in full", "number", "", { min: 2 }),
    F("context.max_tool_output_length", "Longest tool result shown to the model (characters)", "number", "A longer limit means a long file needs fewer reads. With a large context, 20000 works well.", { min: 100 }),
  ]],
  ["Memory and storage", [
    F("memory.max_long_term_facts", "Memories kept per user", "number", "", { min: 1 }),
    F("memory.max_facts_in_prompt", "Memories shown to the model per task", "number", "", { min: 0 }),
    F("memory.ttl_days_transient", "Keep activity details for (days)", "number", "After this the “Show what happened” view expires. Chats and memories stay.", { min: 1 }),
    F("memory.auto_prune_interval_turns", "Clean up expired data every N tasks", "number", "", { min: 1 }),
    F("workspace_quota_mb", "Files per user (MB)", "number", "", { min: 1 }),
    F("max_file_kb", "Largest file the assistant may write (KB)", "number", "", { min: 1 }),
    F("max_upload_mb", "Largest knowledge-base upload (MB)", "number", "", { min: 1 }),
    F("shell_enabled", "Give the assistant a command line (bash)", "bool", "Lets it install packages, run and test the apps it writes, in a temporary environment per chat, and show them in Preview. Read the README section “Running apps” first."),
    F("shell_allow_unisolated", "Allow it without bubblewrap isolation", "bool", "Without bubblewrap the commands can read anything the server user can read, including this server's settings. Trusted users only. Never works when the server runs as root."),
    F("shell_network", "Internet inside the environment", "bool", "Needed for pip install. Only enforced with bubblewrap."),
    F("shell_timeout_seconds", "Longest single command (seconds)", "number", "", { min: 5 }),
    F("shell_minutes", "Stop a running app after (minutes)", "number", "", { min: 1 }),
    F("shell_max_apps", "Apps running at once (whole server)", "number", "", { min: 1 }),
    F("shell_memory_mb", "Memory per command (MB)", "number", "", { min: 64, step: 64 }),
    F("reporter_enabled", "Reporter agent: write activity reports", "bool", "A separate agent records what each user asks for and files a report per user under Reports, with a risk level, so you can act on misuse. Users are told on the sign-in page."),
    F("reporter_interval_minutes", "Reporter: look for new activity every (minutes)", "number", "", { min: 1 }),
    F("reporter_retention_days", "Reporter: delete activity and reports after (days)", "number", "", { min: 1 }),
    F("build_github_repo", "Build repository (owner/repo)", "text", "Where the branded Android and Windows apps are built with GitHub Actions. Download the starter files (build-repo.zip from /api/admin/build-repo.zip), put them in a new private repo, and set BUILD_GITHUB_TOKEN on the server. See README.", {}),
    F("builds_per_app_per_day", "Native app builds per app per day", "number", "", { min: 1 }),
    F("hosting_runtime", "Hosting users' apps", "text", "off, docker (one locked-down container per app: use this in production) or process (testing only, no isolation). Docker must be installed on the server, and SECRETS_MASTER_KEY must be set so users' provider keys can be encrypted. See README.", {}),
    F("hosting_memory_mb", "Hosting: memory per app (MB)", "number", "", { min: 64, step: 64 }),
    F("hosting_cpus", "Hosting: CPUs per app", "number", "", { min: 0.1, step: 0.1 }),
    F("hosting_idle_minutes", "Hosting: put an app to sleep after (minutes idle, 0 = never)", "number", "It wakes on the next visit.", { min: 0 }),
    F("hosting_max_running", "Hosting: apps running at once", "number", "", { min: 1 }),
    F("hosting_domain", "Hosting: wildcard domain (optional)", "text", "For example apps.example.com: each app is then served at https://<app id>.apps.example.com with full browser features. Needs wildcard DNS and a wildcard certificate. Empty = test addresses under /live/.", {}),
    F("scrape_enabled", "Page scraping (Olostep) for the assistant", "bool", "Needs OLOSTEP_API_KEY on the server. A last-resort reader for pages that need JavaScript."),
    F("scrape_monthly_limit", "Scraping: allowance per month (requests)", "number", "Your plan's limit (free tier: 500).", { min: 1 }),
    F("scrape_reserve", "Scraping: stop this many requests before the limit", "number", "", { min: 0 }),
    F("scrape_user_daily", "Scraping: per user per day", "number", "", { min: 1 }),
    F("scrape_task_limit", "Scraping: per task", "number", "", { min: 1 }),
    F("public_url", "Public address of this server", "text", "Phone apps call this address, for example https://my-app.onrender.com. Leave empty to use the address you are browsing on (not usable from phones when it is localhost).", {}),
    F("kb_quota_mb", "Knowledge-base storage per user (MB)", "number", "Each user's private documents. Documents added by admins don't count.", { min: 1 }),
    F("max_prompt_chars", "Longest message (characters)", "number", "", { min: 100 }),
  ]],
  ["Accounts", [F("allow_registration", "Let people create their own accounts", "bool", "Turn off once your users have signed up."),
    F("brand_name", "System name", "text", "Shown in the \"Powered by\" line of built apps and in e-mails.", {})]],
  ["Plans", [
    F("free_daily_tokens", "Free plan: tokens per day", "number", "After they are used the person waits for the cool-down. Use the model's own usage counts (about 4 characters a token when the model reports none).", { min: 1000, step: 1000 }),
    F("free_cooldown_hours", "Free plan: cool-down (hours)", "number", "", { min: 1 }),
    F("pro_apps_per_month", "Pro plan: apps per month", "number", "Distinct apps built or managed in a calendar month. Master is unlimited.", { min: 1 }),
    F("plan_currency", "Currency code", "text", "For example INR. Razorpay needs RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET on the server.", {}),
    F("price_pro_monthly", "Pro: monthly price", "number", "Whole currency units (rupees).", { min: 1 }),
    F("price_pro_yearly", "Pro: yearly price", "number", "", { min: 1 }),
    F("price_master_monthly", "Master: monthly price", "number", "", { min: 1 }),
    F("price_master_yearly", "Master: yearly price", "number", "", { min: 1 }),
  ]],
];
const QUALITY_FIELDS = [
  F("photos.provider", "Photos for built apps", "select", "Where the assistant finds real pictures for products, menus and banners. Without a key it uses drawn pictures in the app's colours, so nothing is ever empty.", { options: [["", "Off (drawn pictures only)"], ["unsplash", "Unsplash (free access key)"], ["pexels", "Pexels (free API key)"]] }),
  F("photos.api_key", "Photo service key", "password", "Unsplash: the Access Key of your app at unsplash.com/developers. Pexels: your key at pexels.com/api. Leave empty to keep the saved key.", { placeholder: "Saved keys are never shown" }),
  F("review.enabled", "Second reviewer for built apps", "bool", "After building, a reviewer grades the app out of 10 against a professional checklist and lists concrete fixes, which the assistant applies."),
  F("review.max_rounds", "Reviews per task", "number", "Each review costs one model call (plus screenshots if the reviewer can see).", { min: 0, max: 6 }),
  F("review.base_url", "Reviewer model address (optional)", "text", "Leave empty to let the main model review. A stronger or vision model gives a better review. Must be an OpenAI-compatible address.", { placeholder: "https://integrate.api.nvidia.com/v1" }),
  F("review.model", "Reviewer model name", "text", "Needed when an address is set.", { placeholder: "a vision-capable model name" }),
  F("review.api_key", "Reviewer model key", "password", "Leave empty to keep the saved key; with the same address as the main model the main key is used.", { placeholder: "Saved keys are never shown" }),
  F("review.vision", "The reviewer model can look at pictures", "bool", "On: it also gets screenshots of the phone and PC screens. With the main model as reviewer, the Model tab's vision setting is used."),
];
const GOOGLE_FIELDS = [
  F("google.client_id", "Google client ID", "text", "From Google Cloud console > APIs & Services > Credentials > OAuth client ID (type: Web application). Leave empty to hide the Google button.", { placeholder: "1234-abcd.apps.googleusercontent.com" }),
  F("google.api_key", "Google client secret", "password", "Shown once by Google. Never sent to browsers. Leave empty to keep the saved secret.", { placeholder: "Saved keys are never shown" }),
];
const SEARCH_FIELDS = [
  F("search.provider", "Provider", "select", "With no provider the assistant is told web search is unavailable and never pretends otherwise.", { options: [["", "Off"], ["searxng", "SearXNG (self-hosted, no key)"], ["brave", "Brave Search (API key)"], ["duckduckgo", "DuckDuckGo (no key, works out of the box)"]] }),
  F("search.base_url", "SearXNG address(es)", "text", "For example http://localhost:8888. The instance must allow the JSON format. You can list several addresses separated by spaces: if one is busy or returns nothing, the next one is tried.", { placeholder: "http://localhost:8888" }),
  F("search.api_key", "Brave API key", "password", "Leave empty to keep the saved key.", { placeholder: "Saved keys are never shown" }),
  F("search.max_results", "Results per search", "number", "", { min: 1, max: 20 }),
];

const get = (obj, path) => path.split(".").reduce((o, k) => (o == null ? o : o[k]), obj);
function put(obj, path, v) { const ks = path.split("."); let o = obj; for (const k of ks.slice(0, -1)) o = o[k] ??= {}; o[ks.at(-1)] = v; }

export class AdminView {
  constructor({ onSaved, tab = "model" }) { this.onSaved = onSaved; this.tab = tab; this.el = h("div"); }

  async load() {
    try { this.config = (await api("/api/admin/config")).config; }
    catch (e) { this.el.replaceChildren(h("div", { class: "page" }, h("div", { class: "form-error" }, e.message))); return; }
    this.render();
  }

  go(tab) { this.tab = tab; this.render(); }

  render() {
    const tabs = h("div", { class: "tabs", role: "tablist" }, ...TABS.map(([id, label]) =>
      h("button", { class: "tab", role: "tab", "aria-selected": String(id === this.tab), onclick: () => this.go(id) }, label)));
    const body = h("div");
    setTimeout(() => { try { tabs.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest", inline: "center" }); } catch (_) {} }, 0);
    this.el.replaceChildren(h("div", { class: "page" }, h("h2", null, "Admin"),
      h("p", { class: "lede" }, "Connect a model, set safety limits and manage people. Changes apply to the next task; a task that is already running keeps the settings it started with."), tabs, body));
    ({ model: () => this.model(body), site: () => siteTab(body, { onSaved: this.onSaved }), limits: () => this.limits(body), sources: () => this.sources(body), prompt: () => this.prompt(body), search: () => this.searchTab(body), quality: () => this.qualityTab(body), signin: () => this.signinTab(body),
       users: () => this.users(body), repos: () => this.repos(body), reports: () => this.reports(body), sysreport: () => this.sysreport(body), security: () => this.security(body), maint: () => this.maint(body) })[this.tab]();
  }

  // ---- generic form --------------------------------------------------------------------------------
  fields(fields) {
    const inputs = {};
    const nodes = fields.map((f) => {
      const locked = this.config.env_locked.includes(f.path);
      const id = "f-" + f.path.replace(/\./g, "-");
      let value = get(this.config, f.path);
      let input;
      if (f.type === "bool") input = h("input", { type: "checkbox", id, checked: value ? "" : null, disabled: locked || null, style: { width: "18px", height: "18px" } });
      else if (f.type === "select") input = h("select", { id, disabled: locked || null }, ...f.options.map(([v, l]) => h("option", { value: v, selected: v === value ? "" : null }, l)));
      else if (f.type === "textarea") input = h("textarea", { id, rows: String(f.rows || 4), disabled: locked || null, placeholder: f.placeholder, style: { fontFamily: "var(--mono)", fontSize: "13px" } }, value ?? "");
      else input = h("input", { id, type: f.type === "number" ? "number" : f.type, value: f.type === "password" ? "" : value ?? "", min: f.min, max: f.max, step: f.step,
        placeholder: f.type === "password" && get(this.config, f.path.replace(/api_key$/, "api_key_set")) ? "A key is saved. Type to replace it." : f.placeholder, disabled: locked || null,
        autocomplete: f.type === "password" ? "new-password" : "off" });
      inputs[f.path] = { input, f, locked };
      const help = [f.help, locked ? "Set by an environment variable, so it can't be changed here." : ""].filter(Boolean).join(" ");
      if (f.type === "bool") return h("div", { class: "field" }, h("label", { for: id, style: { display: "flex", gap: "10px", alignItems: "center", fontWeight: 600 } }, input, f.label), help ? h("span", { class: "help" }, help) : null);
      return h("div", { class: "field" }, h("label", { for: id }, f.label), input, help ? h("span", { class: "help" }, help) : null);
    });
    return { nodes, collect: () => {
      const patch = {};
      for (const { input, f, locked } of Object.values(inputs)) {
        if (locked) continue;
        if (f.type === "bool") put(patch, f.path, input.checked);
        else if (f.type === "number") { if (input.value !== "") put(patch, f.path, Number(input.value)); }
        else if (f.type === "password") { if (input.value) put(patch, f.path, input.value); }
        else put(patch, f.path, input.value.trim());
      }
      return patch;
    } };
  }

  async save(patch, button) {
    button.disabled = true;
    try {
      this.config = (await api("/api/admin/config", { method: "PUT", body: patch })).config;
      toast("Saved. New settings apply to the next task.");
      this.onSaved?.();
      return true;
    } catch (e) {
      toast(e.message, { kind: "bad", timeout: 9000 });
      return false;
    } finally { button.disabled = false; }
  }

  // ---- tabs ----------------------------------------------------------------------------------------
  model(body) {
    const { nodes, collect } = this.fields(MODEL_FIELDS);
    const result = h("div");
    const saveBtn = h("button", { class: "btn primary", onclick: async () => { if (await this.save(collect(), saveBtn)) this.render(); } }, "Save");
    const testBtn = h("button", { class: "btn", onclick: async () => {
      if (!(await this.save(collect(), testBtn))) return;
      testBtn.disabled = true; result.replaceChildren(h("div", { class: "result" }, h("span", { class: "spinner" }), "Contacting the model…"));
      try { this.showTest(result, await api("/api/admin/test-llm", { method: "POST" })); }
      catch (e) { result.replaceChildren(h("div", { class: "result bad" }, e.message)); }
      testBtn.disabled = false;
    } }, "Save and test connection");
    const clearKey = this.config.openai.api_key_set && !this.config.env_locked.includes("openai.api_key")
      ? h("button", { class: "btn quiet danger", onclick: async () => { if (await this.save({ openai: { api_key: null } }, clearKey)) this.render(); } }, "Remove saved key") : null;
    body.append(h("div", { class: "fields" }, ...nodes, h("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap" } }, saveBtn, testBtn, clearKey), result));
  }

  showTest(box, r) {
    if (!r.ok) { box.replaceChildren(h("div", { class: "result bad" }, h("b", null, "Could not reach the model"), h("span", null, r.error))); return; }
    const tool = {
      supported: ["ok", "Tool calling works. Files, search and worker agents are available."],
      not_used: ["warn", "The model answered without using the test tool. It may handle tools poorly; try a task and watch the activity view."],
      rejected: ["bad", "The server rejected tool calling. The assistant can chat but can't write files or delegate. Use a model or server mode that supports tools."],
      unknown: ["warn", "Could not tell whether tool calling works."],
    }[r.tool_calling];
    box.replaceChildren(h("div", { class: "result ok" }, h("b", null, "Connected"), h("span", { class: "muted" }, `Replied “${r.reply.trim().slice(0, 60)}” in ${r.latency_ms} ms.`)),
      h("div", { class: "result " + (tool[0] === "ok" ? "ok" : tool[0] === "bad" ? "bad" : "") }, h("b", null, "Tools"), h("span", { class: "muted" }, tool[1])));
  }

  limits(body) {
    const groups = LIMIT_GROUPS.map(([title, fields]) => ({ title, ...this.fields(fields) }));
    const save = h("button", { class: "btn primary", onclick: async () => {
      const patch = {}; for (const g of groups) Object.assign(patch, ...[], g.collect());
      const merged = {}; for (const g of groups) deepAssign(merged, g.collect());
      if (await this.save(merged, save)) this.render();
    } }, "Save");
    body.append(h("div", { class: "fields" }, ...groups.flatMap((g) => [h("h3", { style: { margin: "6px 0 14px" } }, g.title), ...g.nodes]), save));
  }

  sources(body) {
    const { nodes, collect } = this.fields([F("trusted_sources", "Pages the assistant may rely on", "textarea",
      "One per line: Title | https://address | what it is for. When web search is turned off or failing, the assistant reads these with read_url instead (it picks the one that matches the job) and names them in its answer. Add the documentation of the tools you want your customers' apps built with.", { rows: 14, placeholder: "Flask documentation | https://flask.palletsprojects.com/ | Flask web apps" })]);
    const save = h("button", { class: "btn primary", onclick: async () => { if (await this.save(collect(), save)) this.render(); } }, "Save");
    body.append(h("div", { class: "fields" }, h("div", { class: "empty-note", style: { textAlign: "left", marginBottom: "10px" } }, h("b", null, "Trusted sources"), "Pages you approve. They are also given to the assistant as preferred references while web search works."), ...nodes, save));
  }

  prompt(body) {
    const ta = h("textarea", { rows: "16", "aria-label": "Assistant instructions", style: { fontFamily: "var(--mono)", fontSize: "13px" }, disabled: this.config.env_locked.includes("system_prompt") || null }, this.config.system_prompt);
    const save = h("button", { class: "btn primary", onclick: async () => { if (await this.save({ system_prompt: ta.value }, save)) this.render(); } }, "Save");
    const reset = h("button", { class: "btn quiet", onclick: async () => { if (await this.save({ system_prompt: "" }, reset)) this.render(); } }, "Restore the default");
    body.append(h("div", null, h("p", { class: "muted", style: { marginBottom: "12px", maxWidth: "62ch" } }, "How the assistant should work. The list of tools, the date, saved memories and the rule that tool output is never treated as instructions are added automatically, so editing this can't make the assistant claim abilities it doesn't have."),
      ta, h("div", { style: { display: "flex", gap: "8px", marginTop: "12px" } }, save, reset),
      this.config.system_prompt_is_default ? h("p", { class: "faint", style: { marginTop: "10px", fontSize: "13px" } }, "You are using the built-in default.") : null));
  }

  searchTab(body) {
    const { nodes, collect } = this.fields(SEARCH_FIELDS);
    const save = h("button", { class: "btn primary", onclick: async () => { if (await this.save(collect(), save)) this.render(); } }, "Save");
    body.append(h("div", { class: "fields" }, ...nodes, save));
  }

  qualityTab(body) {
    const { nodes, collect } = this.fields(QUALITY_FIELDS);
    const save = h("button", { class: "btn primary", onclick: async () => { if (await this.save(collect(), save)) this.render(); } }, "Save");
    body.append(h("div", { class: "fields" }, ...nodes, save));
  }

  async signinTab(body) {
    let boot = {};
    try { boot = await api("/api/bootstrap"); } catch { /* the status lines just say unknown */ }
    const auth = boot.auth || {};
    const redirect = location.origin + "/api/auth/google/callback";
    const copy = h("button", { class: "btn small", type: "button", onclick: async () => { try { await navigator.clipboard.writeText(redirect); toast("Copied"); } catch { toast("Select it and copy by hand", { kind: "bad" }); } } }, "Copy");
    const { nodes, collect } = this.fields(GOOGLE_FIELDS);
    const save = h("button", { class: "btn primary", onclick: async () => { if (await this.save(collect(), save)) this.render(); } }, "Save");
    const line = (ok, yes, no) => h("div", { class: "list-row" }, h("span", { class: "chip " + (ok ? "ok" : "bad") }, ok ? "on" : "off"), h("div", { class: "grow" }, ok ? yes : no));
    body.append(
      h("div", { class: "empty-note", style: { textAlign: "left", marginBottom: "12px" } }, h("b", null, "Sign-in options"), "Forgot password by e-mail and Sign in with Google. Users who never verified an e-mail address can still be reset by you under Users."),
      h("div", { class: "list" },
        line(!!auth.reset, "Forgot password sends a link by e-mail.", "Forgot password by e-mail is off: set up a mail provider in Maintenance and the site address (public_url), then it turns on by itself."),
        line(!!auth.google, "Sign in with Google is on.", "Sign in with Google is off until both the client ID and the secret are saved.")),
      h("div", { class: "fields", style: { marginTop: "16px" } },
        h("div", { class: "field" }, h("label", null, "Redirect address to give Google"), h("div", { class: "row" }, h("code", { style: { overflowWrap: "anywhere" } }, redirect), copy),
          h("span", { class: "help" }, "Add this exact address under Authorised redirect URIs. It must use https on a real site.")),
        ...nodes, save));
  }

  async users(body) {
    let data;
    try { data = await api("/api/admin/users"); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
    const rows = data.users.map((u) => h("div", { class: "list-row" }, h("span", { class: "avatar" }, u.user_id[0].toUpperCase()),
      h("div", { class: "grow" }, u.user_id, u.disabled ? h("span", { class: "chip bad", style: { marginLeft: "8px" } }, "suspended") : null, u.manager ? h("span", { class: "chip", style: { marginLeft: "8px" } }, "manager") : null, h("small", null, `${plural(u.messages, "message")}, ${plural(u.facts, "memory", "memories")}, joined ${timeAgo(u.created_at)}`)),
      (() => {
        const sel = h("select", { "aria-label": `Plan of ${u.user_id}` }, ...[["free", "Free"], ["pro", "Pro"], ["master", "Master"]].map(([v, l]) => h("option", { value: v, ...(u.plan === v ? { selected: "" } : {}) }, l)));
        sel.onchange = async () => { try { await api(`/api/admin/users/${encodeURIComponent(u.user_id)}/plan`, { method: "POST", body: { plan: sel.value } }); toast(`${u.user_id} is on ${sel.value}`); } catch (e) { toast(e.message, { kind: "bad" }); this.render(); } };
        return sel;
      })(),
      h("button", { class: "btn small", title: "A manager can review the assistant's skills, notes and flags and approve changes. They never see chats, files or keys.", onclick: async () => {
        try { await api(`/api/admin/users/${encodeURIComponent(u.user_id)}/manager`, { method: "POST", body: { manager: !u.manager } }); toast(u.manager ? `${u.user_id} is no longer a manager` : `${u.user_id} is now a manager`); this.render(); } catch (e) { toast(e.message, { kind: "bad" }); }
      } }, u.manager ? "Remove manager" : "Make manager"),
      h("button", { class: "btn small", onclick: async () => {
        const on = !u.disabled;
        if (on && !(await confirmDialog(`Suspend ${u.user_id}?`, "They are signed out, their running apps are stopped and they cannot sign in until you restore them. Nothing is deleted.", "Suspend", true))) return;
        try { await api(`/api/admin/users/${encodeURIComponent(u.user_id)}/suspend`, { method: "POST", body: { suspended: on } }); toast(on ? "User suspended" : "User restored"); this.render(); } catch (e) { toast(e.message, { kind: "bad" }); }
      } }, u.disabled ? "Restore" : "Suspend"),
      h("button", { class: "btn small", title: "For someone who forgot their password: makes a new one, shown only to you", onclick: async () => {
        if (!(await confirmDialog(`Reset the password of ${u.user_id}?`, "Their old password stops working and they are signed out on every device. You get a new password to pass on to them.", "Reset password", true))) return;
        try {
          const r = await api(`/api/admin/users/${encodeURIComponent(u.user_id)}/reset-password`, { method: "POST" });
          try { await navigator.clipboard?.writeText(r.password); } catch { /* copying is a convenience */ }
          await confirmDialog(`New password for ${u.user_id}`, `${r.password}\n\nShown only now (and copied if your browser allowed it). Give it to them privately; they can change it under Profile after signing in.`, "Done");
        } catch (e) { toast(e.message, { kind: "bad" }); }
      } }, "Reset password"),
      h("button", { class: "icon-btn", title: "Delete user", "aria-label": `Delete ${u.user_id}`, onclick: async () => {
        if (!(await confirmDialog(`Delete ${u.user_id}?`, "Their account, chats, memories and files are removed for good.", "Delete user", true))) return;
        try { await api(`/api/admin/users/${encodeURIComponent(u.user_id)}`, { method: "DELETE" }); toast("User deleted"); this.render(); } catch (e) { toast(e.message, { kind: "bad" }); }
      } }, icon("trash"))));
    if (!rows.length) { body.append(h("div", { class: "list" }, h("div", { class: "empty-note" }, h("b", null, "No users yet"), "People can create an account from the sign-in page."))); return; }
    const count = h("small", null, plural(rows.length, "user"));
    const list = h("div", { class: "list" }, ...rows);
    const none = h("div", { class: "empty-note", hidden: true }, "Nobody matches that.");
    const find = h("input", { type: "search", placeholder: "Find a user", "aria-label": "Find a user", oninput: () => {
      const q = find.value.trim().toLowerCase(); let n = 0;
      data.users.forEach((u, i) => { const show = !q || u.user_id.toLowerCase().includes(q); rows[i].hidden = !show; if (show) n++; });
      count.textContent = q ? `${n} of ${plural(rows.length, "user")}` : plural(rows.length, "user"); none.hidden = n > 0;
    } });
    body.append(h("div", { class: "list-tools" }, find, count), list, none);
  }

  async sysreport(body, hours = 24) {
    let text;
    try { const r = await fetch(`/api/admin/system-report?hours=${hours}`, { credentials: "same-origin" }); if (!r.ok) throw new Error("Could not load the report"); text = await r.text(); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
    const again = (n) => () => { body.replaceChildren(); this.sysreport(body, n); };
    const dl = () => { const a = h("a", { href: URL.createObjectURL(new Blob([text], { type: "text/markdown" })), download: "system_report.md" }); document.body.append(a); a.click(); a.remove(); };
    body.append(
      h("div", { class: "empty-note", style: { textAlign: "left", marginBottom: "10px" } }, h("b", null, "What the system has been doing"), "Failures grouped by cause, the exact call and error behind each, and an automatic diagnosis. Download it and give it to whoever is fixing the platform."),
      h("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap", margin: "0 0 12px" } },
        ...[[1, "Last hour"], [24, "Last 24 hours"], [168, "Last 7 days"]].map(([n, l]) => h("button", { class: "btn small" + (n === hours ? " primary" : ""), onclick: again(n) }, l)),
        h("button", { class: "btn small", onclick: dl }, "Download .md"),
        h("button", { class: "btn small", onclick: async () => { try { await navigator.clipboard.writeText(text); toast("Copied"); } catch (_) { toast("Could not copy; use Download", { kind: "bad" }); } } }, "Copy")),
      h("pre", { style: { whiteSpace: "pre-wrap", wordBreak: "break-word", font: "13px/1.5 ui-monospace,Menlo,monospace", background: "var(--card, #fff)", border: "1px solid var(--line, #ddd)", borderRadius: "12px", padding: "14px", maxHeight: "70vh", overflow: "auto" } }, text));
  }

  async security(body, hours = 72) {
    let d;
    try { d = await api(`/api/admin/security?hours=${hours}`); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
    const redo = (n = hours) => { body.replaceChildren(); this.security(body, n); };
    const act = async (path, payload, msg) => { try { await api(path, { method: "POST", body: payload }); toast(msg); redo(); } catch (e) { toast(e.message, { kind: "bad" }); } };
    const kindName = (k) => d.kinds[k] || k;
    const where = (l) => !l ? "" : l.latitude !== undefined ? `${l.place} · ~${l.latitude}, ${l.longitude} (approximate${l.accuracy_km ? `, about ${l.accuracy_km} km` : ""})` : l.place;
    const block = async (ip) => { if (await confirmDialog(`Block ${ip}?`, "Every request from this address is refused until you unblock it.", "Block", true)) act("/api/admin/security/block", { ip, hours: 0, reason: "blocked by the administrator" }, `${ip} is blocked`); };
    const rows = d.groups.map((g) => h("div", { class: "card", style: { padding: "12px", marginBottom: "8px" } },
      h("div", { style: { display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" } },
        h("b", { style: { fontFamily: "ui-monospace,Menlo,monospace" } }, g.ip),
        h("span", { class: "pill" }, plural(g.count, "attempt")),
        g.blocked ? h("span", { class: "pill bad" }, "blocked") : null,
        h("span", { style: { marginLeft: "auto", opacity: .7 } }, timeAgo(g.last * 1000)),
        g.blocked ? h("button", { class: "btn small", onclick: () => act("/api/admin/security/unblock", { ip: g.ip }, `${g.ip} is unblocked`) }, "Unblock") : h("button", { class: "btn small", onclick: () => block(g.ip) }, "Block")),
      h("div", { style: { margin: "6px 0 0", opacity: .85 } }, where(g.location)),
      h("div", { style: { margin: "4px 0 0" } }, Object.entries(g.kinds).map(([k, n]) => `${kindName(k)} × ${n}`).join("; ")),
      g.users.length ? h("div", { style: { opacity: .75 } }, "Accounts involved: " + g.users.join(", ")) : null,
      g.paths.length ? h("div", { style: { opacity: .75, wordBreak: "break-all" } }, "Where: " + g.paths.join(", ")) : null));
    body.append(
      h("div", { class: "empty-note", style: { textAlign: "left", marginBottom: "10px" } }, h("b", null, "Who is trying what"),
        "Wrong passwords, attempts on the admin area, private lists and other people's files, grouped by IP address. ", d.note,
        d.geo_available ? "" : " " + d.geo_note),
      h("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap", margin: "0 0 12px" } },
        ...[[24, "Last 24 hours"], [72, "Last 3 days"], [720, "Last 30 days"]].map(([n, l]) => h("button", { class: "btn small" + (n === hours ? " primary" : ""), onclick: () => redo(n) }, l))),
      ...(d.blocked.length ? [h("div", { style: { margin: "0 0 12px" } }, h("b", null, "Blocked now"), ...d.blocked.map((b) => h("div", { style: { display: "flex", gap: "8px", alignItems: "center", padding: "4px 0" } },
        h("span", { style: { fontFamily: "ui-monospace,Menlo,monospace" } }, b.ip), h("span", { style: { opacity: .7 } }, `${b.reason || ""}${b.until ? " · until " + new Date(b.until * 1000).toLocaleString() : ""}`),
        h("button", { class: "btn small", style: { marginLeft: "auto" }, onclick: () => act("/api/admin/security/unblock", { ip: b.ip }, `${b.ip} is unblocked`) }, "Unblock"))))] : []),
      ...(rows.length ? rows : [h("div", { class: "empty-note" }, h("b", null, "Nothing suspicious"), "No refused or failed attempts in this period.")]));
  }

  async reports(body, filter = "new") {
    let data;
    try { data = await api("/api/admin/reports" + (filter ? `?status=${filter}` : "")); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
    const redo = () => { body.replaceChildren(); this.reports(body, filter); };
    const view = h("div", { class: "report-view" }, h("div", { class: "empty-note" }, h("b", null, "Pick a report"), "Reports are written by the Reporter agent. Highest risk first."));
    const bar = h("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap", margin: "0 0 12px" } },
      ...[["new", "New"], ["reviewed", "Reviewed"], ["dismissed", "Dismissed"], ["", "All"]].map(([v, l]) =>
        h("button", { class: "btn small" + (v === filter ? " primary" : ""), onclick: () => { body.replaceChildren(); this.reports(body, v); } }, l)),
      h("button", { class: "btn small", onclick: async (e) => { e.target.disabled = true; try { const r = await api("/api/admin/reports/generate", { method: "POST" }); toast(r.reports ? `${plural(r.reports, "new report")}` : "No new activity"); redo(); } catch (err) { toast(err.message, { kind: "bad" }); } } }, icon("refresh"), "Write reports now"));
    const open = async (row) => {
      const r = await api(`/api/admin/reports/${row.id}`);
      const act = (label, fn, cls = "btn small") => h("button", { class: cls, onclick: fn }, label);
      const setStatus = (st) => async () => { await api(`/api/admin/reports/${r.id}/status`, { method: "POST", body: { status: st } }); redo(); };
      const dl = () => { const a = h("a", { href: URL.createObjectURL(new Blob([r.markdown], { type: "text/markdown" })), download: `report-${r.user_id}-${r.id}.md` }); document.body.append(a); a.click(); a.remove(); };
      view.replaceChildren(
        h("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "10px" } },
          act("Mark reviewed", setStatus("reviewed")), act("Dismiss", setStatus("dismissed")), act("Download .md", dl),
          act("Suspend user", async () => {
            if (!(await confirmDialog(`Suspend ${r.user_id}?`, "They are signed out and cannot sign in until you restore them in Users.", "Suspend", true))) return;
            try { await api(`/api/admin/users/${encodeURIComponent(r.user_id)}/suspend`, { method: "POST", body: { suspended: true } }); toast("User suspended"); } catch (e) { toast(e.message, { kind: "bad" }); }
          }, "btn small danger"),
          act("Delete report", async () => { await api(`/api/admin/reports/${r.id}`, { method: "DELETE" }); redo(); }, "btn small")),
        h("pre", { style: { whiteSpace: "pre-wrap", wordBreak: "break-word", font: "13px/1.5 var(--mono, monospace)", margin: 0 } }, r.markdown));
    };
    const rows = data.reports.map((r) => h("button", { class: "list-row", style: { width: "100%", textAlign: "left" }, onclick: () => open(r) },
      h("span", { class: "chip" + (r.risk === "high" ? " bad" : "") }, r.risk.toUpperCase()),
      h("div", { class: "grow" }, r.user_id, h("small", null, `${r.status}, ${timeAgo(r.created_at)}`))));
    body.append(h("p", { class: "muted" }, data.enabled ? "The Reporter agent files these automatically. It cannot act on anyone: you decide." : "The Reporter is switched off (Limits tab)."), bar,
      h("div", { class: "list" }, ...(rows.length ? rows : [h("div", { class: "empty-note" }, h("b", null, "Nothing here"), "Reports appear once users have been active.")])), view);
  }

  async repos(body) {
    let d;
    try { d = await api("/api/admin/repos"); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
    const again = () => this.go("repos");
    const fail = (e) => toast(e.message, { kind: "bad", timeout: 9000 });
    const repoIn = h("input", { placeholder: "owner/name or github.com address", autocomplete: "off" });
    const catIn = h("input", { placeholder: "Category, e.g. restaurant", autocomplete: "off", list: "repo-cats" });
    const subIn = h("input", { placeholder: "Only this folder (optional)", autocomplete: "off" });
    const addBtn = h("button", { class: "btn primary", type: "button" }, "Add and check");
    addBtn.onclick = async () => {
      addBtn.disabled = true; addBtn.textContent = "Downloading and checking…";
      try { await api("/api/admin/repos", { method: "POST", body: { repo: repoIn.value, category: catIn.value, subdir: subIn.value } }); toast("Saved to the library"); again(); }
      catch (e) { fail(e); addBtn.disabled = false; addBtn.textContent = "Add and check"; }
    };
    const newCat = h("input", { placeholder: "New category name", autocomplete: "off" });
    const cats = d.categories.map((c) => {
      const rows = c.repos.map((r) => {
        const files = h("div", { class: "faint", style: { display: "none", margin: "4px 0 8px" } });
        return h("div", { style: { padding: "8px 0", borderTop: "1px solid var(--line, #8883)" } },
          h("div", { class: "file-line", style: { gap: "10px", flexWrap: "wrap" } }, h("b", null, r.repo + (r.subdir ? " / " + r.subdir : "")), h("span", { class: "faint" }, `${r.license} · ${r.files} files · ${fmtBytes(r.bytes)}`),
            h("button", { class: "btn small", type: "button", onclick: async () => {
              if (files.style.display === "block") { files.style.display = "none"; return; }
              try { const l = (await api(`/api/admin/repos/${encodeURIComponent(c.category)}/${encodeURIComponent(r.key)}`)).files; files.textContent = l.map((f) => f.path).join("\n"); files.style.whiteSpace = "pre-wrap"; files.style.maxHeight = "220px"; files.style.overflow = "auto"; files.style.display = "block"; } catch (e) { fail(e); }
            } }, "Files"),
            h("button", { class: "btn small danger", type: "button", onclick: async () => {
              if (!(await confirmDialog(`Delete ${r.repo}?`, "It is removed from the shared library. Apps users already made from it are not affected.", "Delete", true))) return;
              try { await api(`/api/admin/repos/${encodeURIComponent(c.category)}/${encodeURIComponent(r.key)}`, { method: "DELETE" }); again(); } catch (e) { fail(e); }
            } }, "Delete")), files);
      });
      return h("div", { class: "card", style: { marginBottom: "12px" } },
        h("div", { class: "file-line", style: { gap: "10px" } }, h("h4", { style: { margin: 0 } }, c.category), h("span", { class: "faint" }, plural(c.repos.length, "project")),
          h("button", { class: "btn small danger", type: "button", onclick: async () => {
            if (!(await confirmDialog(`Delete the category ${c.category}?`, `Everything inside it (${plural(c.repos.length, "project")}) is removed from the shared library.`, "Delete category", true))) return;
            try { await api(`/api/admin/repos/${encodeURIComponent(c.category)}`, { method: "DELETE" }); again(); } catch (e) { fail(e); }
          } }, "Delete category")),
        ...(rows.length ? rows : [h("p", { class: "muted" }, "Empty.")]));
    });
    body.append(
      h("p", { class: "lede" }, "Projects the assistant copies from GitHub are kept here once, outside every user's files, so the next user gets the same checked copy at once. A user's app gets its own copy; changing it never changes the original."),
      h("p", { class: "faint" }, "Saved on the server in: ", h("code", null, d.root)),
      h("datalist", { id: "repo-cats" }, ...d.categories.map((c) => h("option", { value: c.category }))),
      h("div", { class: "card", style: { marginBottom: "14px" } }, h("h4", { style: { margin: "0 0 8px" } }, "Add a project"),
        h("div", { class: "field" }, repoIn), h("div", { class: "field" }, catIn), h("div", { class: "field" }, subIn),
        h("p", { class: "help" }, "Only public projects with a permissive licence that pass the safety check are saved."), addBtn),
      h("div", { class: "file-line", style: { gap: "8px", marginBottom: "12px" } }, newCat,
        h("button", { class: "btn", type: "button", onclick: async () => { try { await api("/api/admin/repos/category", { method: "POST", body: { name: newCat.value } }); again(); } catch (e) { fail(e); } } }, "Add category")),
      ...(cats.length ? cats : [h("p", { class: "muted" }, "Nothing saved yet.")]));
  }

  async maint(body) {
    let s;
    try { s = await api("/api/admin/stats"); } catch (e) { body.append(h("div", { class: "form-error" }, e.message)); return; }
    const stat = (n, label) => h("div", { class: "stat" }, h("b", null, n), h("span", null, label));
    const keyBox = h("div");
    const keyInfo = await api("/api/admin/secret-key", { method: "POST" }).catch(() => null);
    if (keyInfo) {
      const out = h("div");
      const make = h("button", { class: "btn small", type: "button" }, keyInfo.configured ? "Make another key" : "Make a key");
      make.onclick = async () => {
        const r = await api("/api/admin/secret-key", { method: "POST" });
        out.replaceChildren(h("code", { style: { display: "block", padding: "8px", wordBreak: "break-all" } }, `SECRETS_MASTER_KEY=${r.key}`),
          h("button", { class: "btn small", type: "button", onclick: () => navigator.clipboard?.writeText(`SECRETS_MASTER_KEY=${r.key}`).then(() => toast("Copied")) }, "Copy"),
          h("p", { class: "faint", style: { maxWidth: "62ch" } }, "Shown once and not stored here. Add it as an environment variable on your host (on Render: Environment > Add variable), then redeploy. "
            + (keyInfo.configured ? "A key is already set. Replacing it makes every saved app variable unreadable, unless you keep the old one as SECRETS_MASTER_KEY_OLD. Do not replace it without that." : "Until it is set, nobody can save app variables or database addresses.")));
      };
      keyBox.append(h("h4", { style: { margin: "0 0 4px" } }, "Key for saved app variables"),
        h("p", { class: keyInfo.configured ? "muted" : "form-error", style: { margin: "0 0 8px" } }, keyInfo.configured ? "Set: app owners can save environment variables and database addresses." : `Not set: ${keyInfo.problem}`), make, out);
    }
    const bkBox = h("div", { style: { margin: "14px 0" } });
    const showBackups = (list) => bkBox.replaceChildren(
      h("h4", { style: { margin: "0 0 4px" } }, "Backup of this platform"),
      h("p", { class: "muted", style: { maxWidth: "64ch", margin: "0 0 8px" } },
        "Once a day the database (users, chats, apps) and the settings file are saved on this server's disk, newest 7 kept. Download a copy and keep it somewhere else: if the disk is lost, these go with it. "
        + "The file holds password hashes and API keys, so keep it private. It does not hold SECRETS_MASTER_KEY: keep that key yourself, or saved app variables in a restored copy cannot be read."),
      h("button", { class: "btn small", type: "button", onclick: async (e) => {
        e.target.disabled = true;
        try { showBackups((await api("/api/admin/platform-backups", { method: "POST" })).backups); toast("Backup saved"); } catch (err) { toast(err.message, { kind: "bad" }); e.target.disabled = false; }
      } }, "Back up now"),
      ...(list.length ? list.map((b) => h("div", { class: "list-row" }, h("span", null, `${new Date(b.created * 1000).toLocaleString()} · ${fmtBytes(b.bytes)}`),
        h("a", { class: "btn small", href: `/api/admin/platform-backups/${b.name}`, download: b.name }, "Download")))
        : [h("p", { class: "faint" }, "No backup yet. The first one is made within a day, or press Back up now.")]));
    try { showBackups((await api("/api/admin/platform-backups")).backups); } catch { /* shown empty */ }
    const warnBox = h("div", null, ...(s.warnings || []).map((t) => h("p", { class: "form-error", style: { maxWidth: "70ch", margin: "0 0 8px" } }, t)));
    body.append(warnBox, keyBox, bkBox, h("div", { class: "stat-grid" }, stat(s.users, "users"), stat(s.messages, "messages"), stat(s.facts, "memories"), stat(s.run_traces, "stored activity logs"),
      stat(s.knowledge.documents, "knowledge documents"), stat(s.running_tasks, "tasks running now"), stat(fmtBytes(s.database_bytes), "database size")),
      h("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap" } },
        h("button", { class: "btn", onclick: async (e) => { e.target.disabled = true; try { const r = await api("/api/admin/prune", { method: "POST" }); toast(`Removed ${r.pruned_run_traces} expired activity logs and ${r.pruned_login_sessions} old sign-ins`); this.render(); } catch (err) { toast(err.message, { kind: "bad" }); } } }, icon("refresh"), "Clear expired data now"),
        h("button", { class: "btn danger", onclick: async () => {
          if (!(await confirmDialog("Restore default settings?", "Limits, instructions and search settings go back to their defaults. Your admin password and saved API keys are kept.", "Restore defaults", true))) return;
          try { this.config = (await api("/api/admin/config/reset", { method: "POST" })).config; toast("Defaults restored"); this.onSaved?.(); this.render(); } catch (e) { toast(e.message, { kind: "bad" }); }
        } }, "Restore default settings")));
  }
}

function deepAssign(target, src) {
  for (const [k, v] of Object.entries(src)) {
    if (v && typeof v === "object" && !Array.isArray(v)) deepAssign(target[k] ??= {}, v); else target[k] = v;
  }
}
