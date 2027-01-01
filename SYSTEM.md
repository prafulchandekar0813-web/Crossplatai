# SYSTEM.md: how this system works, how it fails, how to change it

Read this first when you work on the code (you, or an assistant helping you). It is the map. The README says how to run
and use the product; this file says how the pieces fit, what breaks and why, and where to make a change safely.
**Keep it true:** when you change behaviour, change the matching line here in the same edit (see the last section).

## 1. What it is

A FastAPI server (`server.py` -> `llm_agent/api.py`) with a plain-JavaScript web UI (`llm_agent/web_ui`). A user chats; an
assistant (any OpenAI-compatible model) plans, calls tools, writes files into that user's private workspace, builds web
apps, previews them, and can publish them and package them as Android/Windows apps. Around that: accounts and plans,
Razorpay payments, memory and notes, skills, GitHub-based UI starts, and a review area for the administrator and Managers.

Design rules that explain most decisions:

- **Thin layers, one job per file.** `api.py` only authenticates, validates and calls the `Orchestrator`. Logic lives in
  small modules (`notes.py`, `skills.py`, `payments.py`, ...). Pure helpers (`buildcheck.py`, `uilint.py`, `html_text.py`) take
  text in and give findings out, no files or network, so they are easy to test.
- **Async everywhere.** One SQLite connection (WAL) reached through worker threads (`db.py`). No blocking calls in handlers.
- **Security first.** Provider keys are encrypted (`vault.py`), never sent to the browser or the model. The assistant is
  told tool output is untrusted data. Every outbound fetch is checked against private addresses (`web_fetch.py`).
- **The system explains its own failures.** Tools return `{"status":"error","error":"plain sentence"}`; the assistant
  and the UI show that sentence, never a stack trace.
- **Nothing shared goes live without a person.** The curator drafts, the administrator/Manager approves.

## 2. Map of the code

| Area | Files | One line |
|---|---|---|
| Entry | `server.py`, `api.py` | Routes (about 140), auth dependencies `principal`, `reviewer`, admin checks. |
| Task engine | `core/orchestrator.py`, `core/agent.py`, `core/runs.py` | Starts a task, builds the prompt and history, runs the agent loop, stores the answer. |
| Model access | `core/llm_client.py`, `core/patience.py` | OpenAI-style client; waits out 429/5xx instead of failing; detects "context full". |
| Prompt | `core/prompts.py` | The admin's base prompt plus everything that must stay true (date, tools, memory, skills, notes). |
| Limits | `circuit_breaker/*` | Turn/tool/time/token limits, checkpoints, loop detection, `CallCache` (same call = same answer, free). |
| Tools | `tools/registry.py` | Every tool: definition, handler, how it shows in the UI. Add tools here. |
| Files | `tools/file_manager.py` | Sandboxed workspace, patch/edit tools with fuzzy matching and numbered hints. |
| Web | `tools/web_search.py`, `web_research.py`, `web_fetch.py`, `html_text.py`, `web_scrape.py` | Search (SearXNG / Brave / DuckDuckGo, tidy, recency), one-call research, page reader, JS-page data, metered Olostep scraper. |
| GitHub | `tools/github_repos.py`, `skill_files/github-ui.md` | `github_search` and `github_clone` (permissive licences only, zip download, safe unpack, SOURCE.md), scan then copy into its own folder. |
| Repo safety | `repo_scan.py`, `repo_review.py`, `repo_approval.py` | Fixed-rule scan, model review (raise only), the user's "run anyway". |
| Project audit and lock | `project_audit.py`, `project_gate.py`, `analyze_project` tool | Framework/db/admin report, PROJECT.md marker, file tools refuse edits to an unanalysed copy. |
| One place for repo files | `overlay.py`, `file_manager.list(hide_base)`, `usage_bytes`, `github_repos.clone` | `.base.json` lists unchanged library files; they are hidden from the user's Files and quota. |
| Repo library | `repo_library.py`, `github_repos._obtain/_save`, `api` `/api/admin/repos*`, `admin.js` Repo library tab | Shared checked copies by category in `data_dir/repo_library`; clone reads from it first. |
| Ready gate | `readiness.py`, `run_proof.py`, `apps._ready`, `hosting.deploy` | Required checks before build and hosting for copied projects. |
| App data | `datastore.py`, `backups.py`, `hosting.configure_data` | Local (one .db file) or own online database, daily backups. |
| App admin wall | `admin_session.py`, `api.live_proxy`, `admin_live` | Admin paths (`/admin`, `/admin-api`, admin.json paths) only for the owner's Manage session. |
| Pre-flight check | `platform_check.py`, `tools/registry` `_check_build`, `design_presets.py` | What the owner will see after Update, concrete problems, `unchanged` repeat guard, random design direction. |
| Platform content | `content.py`, `api` `dash_content`, `live_proxy` `__wb/content/*`, `hosting` deploy seed | Content kept by the platform: draft, published, starter entries, type checks. |
| Edit design | `designs.py`, `web_ui/design/{render,editor}.js`, `api` `/admin-app/*/design*`, `live_proxy` `__wb/*`, skill `design-kit` | Per-platform design data (draft and published), the shared renderer, the editor tab, publish and the missing-page warning. |
| Admin dashboard | `admin_kit.py`, `web_ui/admin_app.html`, `api` `/admin-app/*` and `/media/*` | Dashboard drawn from `admin.json`; proxies CRUD to the app's `/admin-api`; stores uploads. |
| Context | `context/context_manager.py` | Token estimates, history window, summaries, tool-output compaction. |
| Memory | `memory/store.py`, `notes.py`, `memory/decay.py` | Chat history, short facts, rolling summaries, longer notes; expiry of transient data. |
| Knowledge | `skills.py`, `skill_files/*.md`, `flags.py`, `curator.py`, `scrub.py` | Guides the assistant loads; flags/counters; the drafting loop; privacy scrubbing. |
| Apps | `apps.py`, `appkit.py`, `content_schema.py`, `preview.py`, `hosting.py`, `builders.py`, `buildcheck.py`, `uilint.py`, `runspec.py`, `ci_build.py`, `shell_template/` | Build, preview, publish, host, package. |
| Accounts | `auth.py`, `security.py`, `plans.py`, `payments.py`, `profile.py`, `mail.py`, `mail_templates.py`, `vault.py` | Sessions, roles (admin, Manager, user), plans, Razorpay, e-mail codes, key encryption. |
| Oversight | `audit.py`, `signals.py`, `core/reporter.py` | What users asked and what safety checks refused; per-user reports for the administrator. |
| UI | `web_ui/js/*.js`, `web_ui/styles.css` | No framework: `h()` builds DOM, one class per view. |
| Tests | `tests/`, `tests/fake_llm.py` | `pytest -q`. The fake model is scripted by words in the prompt. |

## 3. What happens when a user sends a message

1. `POST /api/sessions/{id}/chat` checks login, plan limits, size (413) and that no task is already running.
2. The user message is stored (`chat_history`). A `Run` is created; its event log is what the UI streams (SSE).
3. `Orchestrator._run_agents` assembles: system prompt (`prompts.py`: base prompt, date, tool rules, skills catalogue,
   workspace listing, saved facts, **note titles**, session summary) + chat history (`ContextManager.prepare_history`) + the new message.
4. `Agent.run` loops: ask the model (patiently) -> run the tool calls -> add results -> repeat until it answers.
   Per turn it applies: duplicate-call cache, loop detector, per-task limits, checkpoints (renew allowance, compact, carry on),
   token budget, and the once-per-task "prepare first" nudge (research before big code, `app-design` before big HTML/CSS).
5. Tools run through `registry.py` against the user's workspace/shell/web. Large outputs are truncated; old ones compacted.
6. The final text is stored, the trace saved (expires), counters bumped (`metrics`, only if the user allows), the UI gets `final`.

Bigger jobs: `delegate_task` runs worker agents (own lane in the UI) in parallel, up to `max_subagents_per_user`.

## 4. Where data lives (all in one SQLite database unless noted)

- **Per user, private:** `chat_history`, `chat_summaries`, `permanent_facts` (short facts), `notes`, `user_skills`, workspace files
  (disk, `workspace_storage/<user>`), `app_*` tables for their apps, `app_secrets` (encrypted).
- **Shared, reviewed:** `skill_overrides` (approved skill edits), `skill_proposals`, `knowledge_flags` + `metrics` (scrubbed, 30 days).
- **Shared, on disk:** `data_dir/repo_library/<category>/<owner--name>/{files,meta.json}`, the checked GitHub copies every user can start from (admin-managed).
- **Content:** tables `app_content` (draft, published, deleted-until-publish, order) and `app_content_seeded` (a collection's starter content is loaded once).
- **Designs:** table `app_designs` (app_id, platform, draft, published, seed_hash, seed_pages, edited): what the owner edits and what customers get.
- **Admin uploads, on disk:** `data_dir/app_media/<app id>/<16hex>.<ext>`, public at `/media/...`, removed with the app.
- **Hosted apps:** `hosted_apps` also holds `data_mode`, `data_engine`, `data_provider`, `data_configured`, `admin_paths`, `admin_schema` (validated admin.json); `run_proofs` (per user, fingerprint of the files last started in the sandbox). Database addresses live in `app_secrets`; local databases and backups live in Docker volumes and `data_dir/backups`.
- **Money and access:** `users` (role, `manager`, `share_flags`), `subscriptions`, `payments` (one row per Razorpay link; the
  server asks Razorpay if it is paid, never trusts the browser), `auth_sessions`.
- **Expires on its own:** run traces (`transient_logs`), login sessions, flags (30 days). Chat history and facts are never auto-deleted.
- Deleting an account runs `MemoryStore.delete_user_data` (history, summaries, facts, notes, personal skills, traces) and removes its files.

## 5. Memory, notes and skills (what the assistant "knows")

- **Within a chat:** the last messages are sent verbatim. Older ones are folded into `chat_summaries` once the history exceeds its
  budget. History always keeps at least 35% of `summary_trigger_tokens` (`HISTORY_FLOOR`), however big the prompt and tool list are.
- **Across chats:** *facts* (one sentence, always in the prompt, `remember` tool or the Memory page) and *notes* (longer write-ups; only
  titles in the prompt; `save_note` / `read_notes` tools; "Write it up as notes" on the Memory page builds notes from a whole chat).
- **Skills:** the prompt lists names + one-line descriptions; `use_skill(name)` loads the text. Order of precedence for a user:
  their own skill > approved edit (DB) > built-in file. Personal skills are private; reviewers and the curator never read them.
- **Learning loop:** the assistant may `flag_knowledge` (generic, scrubbed) -> daily curator run drafts a skill edit -> a person approves in Review -> live.

## 6. How it fails, and why (symptom -> cause -> where to look -> fix)

| Symptom | Usual cause | Look at | Fix |
|---|---|---|---|
| Assistant forgets after 3-4 messages | History budget squeezed by a big prompt/tool list (fixed: `HISTORY_FLOOR`) or the model's window is smaller than `max_context_tokens` | `ContextManager.prepare_history`, Admin > Limits | Set the limits to the real window of the model; check the "chat summarised" event. |
| "Search provider returned HTTP 429" | Provider rate limit | `web_search.py` | Already spaced, retried, cached; DuckDuckGo is the backup. Add a second SearXNG address or a Brave key. |
| "No readable text (JavaScript)" | Page builds itself in the browser | `web_fetch.py` | Reader uses JSON-LD/embedded data and an archived copy; else `scrape_page` (metered) or find the site's API/feed. |
| Deploy: "The app did not start" with a traceback | Generated code uses an API removed from the newest library (for example Flask `before_first_request`) | `buildcheck.REMOVED`, `skill_files/python-web-apps.md` | Add the pattern to `REMOVED`, and the rule to the skill. Pin versions in requirements. |
| Task stops with "limit reached" | Turn/tool/time/token budget | `circuit_breaker`, Admin > Limits | Checkpoints renew up to `max_checkpoints`; raise limits for big jobs. |
| "Replaced text not found" loops | Patch text differs from file | `file_manager._fuzzy`, `_hint` | Fuzzy match (93%) auto-applies; otherwise numbered lines are returned; the cache stops identical retries. |
| Model 429/503, tasks wait | Provider busy | `core/patience.py` | Waits 10s up to 90s, shared per task, up to `max_wait_seconds`. |
| Tasks vanish after a Render restart | Free hosting restarts lose running tasks | Render logs | Not fixable in code; user sends the message again. Own server later. |
| Ugly or bare app UI | Assistant skipped the design guide | `uilint.py`, `app-design.md`, `github-ui.md` | Held back once until `use_skill("app-design")`; it starts from a cloned open-source UI; lint feedback in `check_build`. |
| Subscribe says payment is not set up | No `RAZORPAY_KEY_ID`/`SECRET` | `payments.py` | Add both env vars. |
| Verification e-mail not sent | Host blocks SMTP ports (Render free), wrong app password, or no mail settings | `mail.py` (the error text names the cause) | Use Brevo or Resend over HTTPS (README, Profile), or fix the Gmail app password. |
| `github_search` says the limit was reached | About 10 unauthenticated searches a minute | `github_repos.py` | Wait, or set `GITHUB_TOKEN`. |
| `github_clone` refuses a repo | Licence not permissive, repo too big, or private | `github_repos.PERMISSIVE`, `MAX_REPO_KB` | Pick another project, or use `subdir`. |
| `github_clone` says blocked / needs_approval | Scan found something (rule names in `repo_scan.RULES`) | `repo_scan.py`, `repo_review.py` | Blocked: next project. Warn: the user replies "run anyway" (typed by them, not the assistant). A false alarm: adjust the rule. |
| Edits to a copied project are refused | `PROJECT.md` has no analysis marker | `project_gate.py` | Call `analyze_project` on the folder. |
| Build or Deploy says "not ready" | A required check in `readiness.py` failed; the message lists each | `readiness.check`, `check_build` | Fix the listed items; run the project in the sandbox again after the last edit (`run_proof.py`). |
| "The name is already used by another app" | Names are unique across users (`apps.name_taken`) | `apps._need_free_name`, tool `check_app_name` | Choose another name. |
| The assistant says it added a page or fixed products but nothing shows | Nothing is deployed until the owner presses Update; or the project files have a problem `check_build` names (`will_show`) | the `check_build` result (`problems`, `will_show`) | Fix the named files; tell the owner: Update, then Edit design or Edit app, then Publish. |
| Customers do not see content the owner edited | Publish was not pressed, or the app reads a hard-coded list or its own table instead of `__wb/content/<name>.json` | `GET <app address>/__wb/content/<name>.json`, the app's customer code | Press Publish; ask the assistant to read the content from that address. |
| Edit design shows no list items | The list's `source` is not a public JSON list of the app, or the app is stopped | the element's source in Edit design, the app's public routes | Set the source to the app's public list (e.g. /api/dishes); the editor shows sample cards when it cannot load. |
| Publish says the app cannot publish yet | the app answered 404/405 at `/admin-api/_publish` | the app's publish routes | Ask the assistant (admin-access, draft and publish), update. |
| Open admin says the app has no admin API yet | `/admin-api/<first collection>` answered 404 | the app's `/admin-api` routes, `admin.json` | Ask the assistant (admin-access, B), update, open again. |
| Open admin says the app has no admin page yet (own-admin projects) | The app answered 404/410 at every admin path (`api.admin_open` probes) | the app's `/admin` routes, `admin.json` | Ask the assistant to add the admin (admin-access, B), update, open again. |
| Admin gives 403 on the app's own address | By design: admin paths are Manage-only | `admin_session.py`, `admin.json` | Open it from Manage app > Open admin. List extra admin paths in `admin.json`. |
| App won't start: "no address is saved" / "needs Docker" | Provider mode without an address | `hosting.data_problem` | Save the address in Manage app, or choose SQLite. |
| Admin/Review controls cut off on a phone | Layout overflow (fixed in `styles.css`) | `.page`, `.list-row` | Keep `.page{width:100%}` and wrapping rows. |
| No browser screenshots of generated UIs | No Chromium on Render | - | Not available there; `uilint` checks the code instead. |

General rule: a failure is **expected** if a tool returned a plain error sentence; a failure is a **bug** if it shows a stack
trace, silent empty output, or a loop. Bugs get a test first (see below), then a fix.

## 7. How to change things (the safe way)

| I want to... | Do this |
|---|---|
| Add a tool | `registry.py`: write `async def _name(ctx, a)` returning `{"status": ...}`; add a `ToolSpec` (definition, handler, label, result summary, `kinds`). Mention it in `prompts.py` only if it needs a rule. Add a test (the fake LLM can call it: see `keepnote` in `fake_llm.py`). |
| Change how the assistant behaves | Prefer a **skill** (`skill_files/*.md`, front matter name + description). Use `prompts.py` only for rules that must hold every time (the prompt is size-sensitive). |
| Add a check for generated apps | `buildcheck.py` (problems stop "ready", warnings advise) or `uilint.py`. Add a case to `tests/test_buildcheck.py`. |
| Add a setting | `config.py` dataclass field + range in `validate`; admin field in `web_ui/js/admin.js`; read via `settings.effective`. |
| Add an API route | `api.py` (thin): auth dependency, call a module, map its error to HTTP. Logic goes in a module. |
| Add a table | `db.py` `CREATE TABLE IF NOT EXISTS` (migrations for new columns go beside the others). Delete per-user rows in `MemoryStore.delete_user_data`. |
| Add a UI screen | `web_ui/js/<name>.js` class with `el` and `load()`; register in `app.js`. Check at 390px wide. |
| Add a search provider | `web_search.py`: a `_name` method, allow the name in `config.py` validation, add it to the admin select. |

Always: `python -m pytest -q` (all green), `python -m pyflakes llm_agent` (no new warnings), and for UI changes look at the page at phone width.

## 8. Keeping this file true

- Changed a module's job? Update section 2. Changed the request flow? Section 3. New table? Section 4. New failure you fixed? Add a row to section 6.
- If a row here and the code disagree, the code wins; fix the row.
- Zip for delivery: `rm -rf data workspace_storage config.json`, then zip without `__pycache__`, `.pytest_cache`, `data`.

## App model, generated files and publishing (latest)

- `app_model.py`: the model (`app.model.json`), `derive()` (generated files), `from_files()` (import), `apply(model, ops)` (all-or-nothing, `ModelError` sentences), section templates, `OPS_HELP`, `summary()`. `tools/app_edit.py` holds `app_view` and `app_edit`; `project_gate.generated_folder()` locks generated files while `app.model.json` exists beside them.
- Content kept by the platform: `app_content`, `app_content_seeded`, `app_content_seed_ids` (starter entries identified by normalised title, so later seeds add only new entries and deleted ones never return). Designs: `app_designs` (draft, published, seed_hash, seed_pages, edited).
- `hosted_apps.review_mode` (default 0): saves publish at once; with review on, the Publish button releases content and designs. Deploy seeding publishes designs when review is off, so pages added by the assistant reach customers.
- Routes: `design/ops` (design operations only: add_page, set_page, remove_page, add_section, add_element, update_element, remove_element, restack); `PUT settings {review}`.
- Renderer extras: gradient (`bg2`, `angle`), `border`, `bw`, `shadow`, element `rail`, list `filter` driven by chips/rail.
- Failure rows: invalid operation -> 400 with a sentence naming it, nothing saved; page missing on one platform -> warning with "Add to <other platform>"; dashboard for an app with screens but no lists shows only Edit design.
- Not verified against a real deployed app, real Docker, live GitHub clones, hosting-domain admin mode or touch dragging on a phone.

## Designer removed
- The Designer page, `/api/designer/*`, `design_library.py`, `design_defaults.py`, the `design_library` tool and `app_edit use_design` are gone. The `app_designs` table (published screens), `design_direction` and `web_ui/design/render.js` stay. Old `design_library` table rows are left in place, unused; the table is no longer created on new databases.

## Working like a careful engineer (latest)
- `core/method.py`: the working method (understand, clarify only what matters, decide, plan small, verify in small steps, diagnose failures, verify before claiming, quality bar, finish cleanly, honesty). Always appended to the orchestrator prompt by `core/prompts.py`, so an admin-edited prompt cannot drop it. `model_hints(model)` adds a short block for the model family (Nemotron today); add a family by extending that function.
- Finish gate (`core/agent.py`, `circuit_breaker.finish_gate`, on by default): the loop tracks `changed` (a MUTATING tool succeeded) and `check_failed` (the last CHECKING tool reported problems/findings). When the model tries to give its final answer in that state it is sent back to verify, at most twice per task. Turn it off in Admin > Limits if a model loops on it.
- `app_brief` (`app_brief.py`): the assistant writes down what it understood (`app.brief.json`), asks at most four questions, gets a yes (`confirmed`), builds, then `review` compares the real app with the brief (platforms, brand, promised features, placeholders, empty lists) and runs `app_look`.
- `app_look` measures: ui.*.json apps at 320/390 (Android) and 900/1280 (Windows); hand-written `index.html` apps at 320/390/768/1280 (overflow, fixed bars leaving the screen, tiny text/targets, broken images, script errors, missing viewport).
- `app_see` + `openai.vision` (Admin > Model): for a vision model only, screenshots are queued in `RunContext.pending_images` and appended as an `image_url` user message after the tool results. With vision off the tool says so and the assistant must not claim to have seen the screens.
- Renderer (`web_ui/design/render.js`): `100dvh` shell with safe-area padding so the tab bar always stays on screen; `reflow()` moves things below text/lists/cart that grew or shrank (never cut off, never overlapping); cart component + Add buttons; customers' orders go to `POST /live/<app>/__wb/order/<private list>` (private lists only, status forced to the first option, 10 orders per 10 minutes per address, private lists never served at `__wb/content`).
- Unverified: nothing here has run against a real deployed server or the real Nemotron endpoint; whether Nemotron VL accepts `image_url` parts in tool-calling chats depends on the host (NVIDIA API accepts them for VL models, but this was not tried).

## System report (debugging) (latest)
`core/sysreport.py` builds `system_report.md` from the saved run traces (`transient_logs`, kept for `memory.ttl_days_transient`). It is NOT the Reporter (that watches users for misuse). Sections: Setup (model, limits, no keys), Health (runs by result, tool failure rates), Diagnosis (automatic causes: name clashes, breaker lockouts, invented tools, cut-off arguments, timeouts, tools rejected by the model host, empty replies), Failures by cause, exact examples (the arguments the model sent and the platform's reply; secrets masked), platform signals (finish gate, checkpoints, waits) and a timeline of every run that did not go cleanly. Failed `tool_end` events now carry `error` and `args_full`. Get it: Admin > System report (Last hour / 24 hours / 7 days, Download, Copy), `GET /api/admin/system-report?hours=24` or `?run=<run id>`, or the file `data/system_report.md`, rewritten (at most every 30 s) after any run with a failure. To add a diagnosis, add a `(regex, sentence)` to `DIAGNOSES`.
- Fixes from the first real system report: `app_edit move_to='<folder>'` relocates an app (model, brief, generated files) because `move_file` cannot touch generated files (the lock message now says so); the prompt tells the assistant to choose one project folder and pass the same `path` to every app tool; `read_file` accepts `paths` (up to 8 small files per call); the report no longer counts the "Not written yet" nudge as a failure and no longer blames "JSON" in file names for malformed arguments.

## Round of fixes after the second system report (latest)
- Arguments: `registry.coerce_args` repairs arrays/objects sent as JSON text, a single object where a list is wanted, numbers and booleans sent as text, before type checks. `app_model._op_shape` accepts `{"type": "add_page"}`, `{"set_app": {...}}` and camelCase op names.
- No blind retries: `agent.failed_calls` remembers a failed call by tool + exact arguments; the same call is refused (with the earlier error) until a file-changing tool or bash has run in between. Network/time-dependent tools (`RETRYABLE`) are exempt.
- Checkpoints: `circuit_breaker.max_checkpoints` default 12 (an already saved value in your config stays; change it under Admin > Limits).
- Extra model parameters: `openai.extra_params` (JSON text, Admin > Model) is merged into every request; `model/messages/tools/stream` etc. are refused. Useful for `top_p`, `frequency_penalty`, `reasoning_effort`, `chat_template_kwargs`.
- Trusted sources: `trusted_sources` (Admin > Trusted sources; one `Title | URL | note` per line, defaults included). They are in the system prompt always; with web search off, or after a failed search (the error lists them), the assistant must open them with `read_url` (the write nudge enforces it).
- Chat: `POST /api/sessions/{sid}/rewind {message_id}` removes that message and everything after it and returns its text (Edit button on every user message). A 429 free-plan cool-down carries `retry_after`; the chat shows a live countdown and a Continue button that turns on when it ends (also shown when opening a chat during a cool-down).
- `app_data_check` (`data_check.py`, needs the bash sandbox): starts the app, fetches its home page, routes found in its code and usual `/api/<list>` spellings, and checks that each seeded list's names appear in what it serves, plus SQLite row counts. Unconnected lists get a specific fix (empty table, wrong table, no database). Pages behind a login are not checked.

## Security log, blocking and the real visitor address (guard.py)
- `client_ip` counts from the RIGHT of X-Forwarded-For (`TRUSTED_PROXY_HOPS`, default 1 when PORT is set i.e. hosted, 0 locally). What the visitor writes on the left is ignored, so addresses cannot be forged to dodge limits or fill the log with someone else's address. All limits (login, app password, orders, sign-ups) use it.
- Logged (table `security_events`, kept 30 days, 500 rows per address): wrong user password, wrong admin password, non-admins on admin/review/designer routes, wrong app id/password in Manage app, requests for an app's private lists (orders), reads outside the user's folder, sign-up floods, automatic blocks.
- 25 failed sign-ins from one address (any usernames) inside 10 minutes blocks it for an hour. The administrator can block/unblock any address in Admin > Security (own address refused). Blocked addresses get 403 on everything except /api/health.
- Location is approximate (country/region/city and the city's middle coordinates) from an offline MaxMind GeoLite2-City file (`data/GeoLite2-City.mmdb` or `GEOIP_DB`; package `maxminddb`). Without the file the tab says so. An address can never give an exact position.

## Header and footer chosen by the assistant (set_chrome)
- `app_model` op `set_chrome {platform, header:{show,title,logo,bg,color,items}, footer:{show,style:tabs|text,text,bg,color,items}}`; stored per platform as `chrome` in the model and in `ui.<platform>.json`; cleaned by `designs._chrome` (max 4 header / 5 footer items, links limited to page:/https/tel/mailto/app:).
- An item is `{label, icon, page | anchor | link}`. `anchor` = an element id: the entry scrolls to that section (from another page it opens the page and then scrolls), so Contact/About/FAQ need no page or tab of their own. The page of an anchor is found from the element id; an item that points nowhere is refused with the list of real targets.
- No footer items = the pages marked `tab` stay the footer (old apps unchanged). Windows shows footer items as the sidebar, with the footer text at its bottom. A footer entry pointing at the cart page keeps its item-count badge.

## Several chats working at once per user
- `max_runs_per_user` (Admin > Limits, default 3, 1 to 10, no restart needed): chats of one user that may work at the same time. Still one task per chat (a second send in a working chat gets 409). The server-wide `max_concurrent_runs` (default 4, restart needed) still caps all users together; tasks above it wait in the queue.
- `RunManager.active_list(user)` / `active_for(user, session)`; `/api/sessions` returns `active_runs` and `max_runs` (and the old `active_run`). Delete/rewind refuse only the working chat. The chat list shows a dot on every working chat and refreshes every 6 s while any is working; opening a working chat re-attaches to its live stream.
- `app_edit` takes a per-(user, app folder) lock, so two chats changing the same app take turns and the second reads what the first saved. Other tools (write_file, patch_file) are not locked: two chats writing the same file can still overwrite each other.
- Not verified: behaviour under real load, the Nemotron host's own rate limit with several chats at once, memory use on the Render instance.

## Docker image with Chromium
`Dockerfile` (python 3.12-slim + `playwright install --with-deps chromium`, non-root user, everything that must survive restarts under `/data`: database, workspaces, `config.json`). `playwright` is in requirements.txt. Build: `docker build -t llm-agent .`; run: `docker run -p 8080:8080 -v llm-agent-data:/data llm-agent`. On Render choose the Docker runtime, attach a persistent disk at `/data`, and use an instance of about 1 GB or more. Not verified: the image was never built here (no Docker daemon in this workspace).
- First real build failed (exit 127): Playwright's bundled Node needs `libatomic.so.1`, which the slim image lacks, and `--with-deps` runs that Node before it can install anything. The Dockerfile now installs `libatomic1` first. The same log showed docling, torch and pytest being installed from the deployer's own requirements.txt (several GB, slow builds); the shipped file keeps them commented out.

## Pictures and the second reviewer (photos.py, reviewer.py)
- `image_search {query, count, orientation}`: with a key (Admin > Quality; Unsplash or Pexels, or env UNSPLASH_ACCESS_KEY / PEXELS_API_KEY / PHOTOS_API_KEY) it returns https photo addresses sized for a phone plus the credit line; it ALWAYS also returns `art`, a drawn picture (`art:<symbol>:<words>`, symbol chosen from the subject by whole-word keywords). Without a key, with no match or when the service fails it returns only the drawn picture and says so (never an error that blocks the build). The prompt and design-kit tell the model that every product, hero and banner needs a picture and to credit photos in the footer text.
- `art:` is accepted by `designs.SRC` and catalog image fields and drawn by `render.js` (`artOf`: gradient in the brand colour, soft shapes, one big symbol; to the right and faded behind hero/banner text, centred on cards). Offline, no network, never a broken box.
- Screenshots and layout probes (`app_look`) now let https images through (everything else outside the app is blocked) so photos show as a customer sees them.
- `app_review {path}`: measurements (`app_look`), the model summary, all the words on the screens, the brief, and (only when the reviewer can see) screenshots go to the reviewer model with a 10-point professional checklist (`reviewer.RUBRIC`); it answers JSON {score, verdict, summary, fixes[]}; parsed strictly (a high-severity fix is never a pass). Admin > Quality: `review.enabled`, `review.max_rounds` (default 2 per task; a review that did not happen is not counted), optional own model (`review.base_url/model/api_key/vision`; the main key is only sent to the same address), otherwise the main model. If the reviewer errors the assistant is told to say the app was not independently reviewed.
- Not verified: the real Unsplash/Pexels APIs (tested against mock responses), a real reviewer model's answers, how well Nemotron applies the fixes.

## Build policy and automatic admin
- The assistant builds anything legal (core/prompts.py, WHAT YOU MAY BUILD). It refuses only illegal or harmful requests: malware, phishing or look-alike sites, fake records, scams and fake reviews, sexual content involving minors, weapons, illegal drug sales, stalking or exposing a private person. Customer sign-in inside built apps is allowed; passwords must be hashed. The section kit is used when the request fits it; the generated-file lock applies to kit apps only (project_gate.py).
- Automatic admin (autoadmin.py): after a deploy, a Python app with no admin of its own (its code and pages never mention an admin; HostingManager.wants_auto) gets one built from its SQLite files and JSON-list files under DATA_DIR. The helper `wb_autoadmin.py` is copied next to the app and run with `docker exec` (or directly for the process runtime); it hides password/token/secret columns, uses parameterised SQL, and checks names against the real schema. Edits are live at once (no Publish step). Other databases get no automatic admin.

## Manage app, slimmed down
- Kit (phone / computer) apps show: Update, Hosting (deploy, restart, stop, log, Open admin, Backups, Database connection, Environment variables with a box view and a .env upload and Save and deploy), the optional app address, Build my app (Android and Windows) and Change the app itself (backend .zip, version, name, logo). Removed from the screen: version/framework boxes, "Who is using it", "Look and message" (heading, colour, announcement), the manual database address with Test connection. Plain front-end apps show the share link, Update (.zip), go back to the previous version and delete.
- "Change the app itself" is back at the bottom (new backend .zip, version, name, logo). Saving a new backend .zip does not touch the live app; pressing **Update** then publishes the content and redeploys the saved files (`/api/apps/manage/publish` returns `redeployed`; `hosted_apps.deployed_digest` remembers which files are live, and `/overview` reports `files_changed`). With no content changes and no new files, Update is still refused as before.
- Only the screens were removed. The API routes (`/api/apps/manage/settings`, `/details`, `/hosting/data*`) still exist, so old clients keep working.
- Checked with a JavaScript lint for undefined names and the test suite; not opened in a real browser.

## Developer mode, users page, app permissions
- **Developer mode** (`developer_mode`, Admin > Limits, default on; `core/prompts.py` `DEVELOPER`): the assistant writes a design note (options with pros and cons, choice, risks, tests) before bigger builds, keeps coupons, plans, prices and roles as data managed in the admin and enforced on the server, uses a standard `users` table, and re-reads its work against the risks. Off = the older step-by-step rules. The legal-only policy and the hard rules (hashed passwords, secrets in env, server-side checks, how the app starts) do not depend on it. Unmeasured: whether it improves results with the real model.
- **Users page** (`autoadmin.is_users`): a SQLite table named users/members/customers/accounts/profiles/subscribers with an email, username, phone or login column is listed first as Users. role/plan/tier/status become dropdowns (defaults plus values already in the table), `*_until`/`expires` columns are dates, blocked/banned/suspended are switches. Password, hash, token and secret columns stay hidden and untouched. It shows only when the app wrote no admin of its own.
- **App permissions** (`ci_build.PERMISSIONS`: notifications, camera, location, microphone, photos): ticked in Manage app > Build my app, sent as the workflow input `permissions`, written by `shell_template/.github/scripts/prepare.py` into the Android manifest and `app_config.json`; `main.dart` asks once after the first page load, with an explanation, via `permission_handler`, and answers WebView camera/microphone/location requests only for ticked items. Windows apps do not ask. The Flutter side was never compiled here: expect to fix the first build. Copy the updated `shell_template` into the build repository.

## Loops are helped out of, not just stopped
- `circuit_breaker.max_loop_recoveries` (Admin > Limits, default 3): when the model resends the same call, the first repeats do not stop the task. A repeated `read_file` of a long file is moved on to the NEXT part by the system (`Agent._loop_help`); a repeated patch or other call gets "Not run, to stop a loop" with exact instructions (and the earlier error). These do not count as failures. A repeated identical failing call is now treated the same way instead of counting toward "N tool calls in a row failed".
- A loop that survives the help stops the task, but may use a checkpoint to start again (at most 2 loop renewals per task, `MAX_LOOP_RENEWALS`, and never more than Max checkpoints). A truly stuck model still stops, bounded by the round and tool-call limits. Set the value to 0 for the old strict behaviour.
- The wrap-up of a loop stop ends with "Stopped because: ... (loop detected)". When the next message in that chat arrives, the model gets a hidden notice with the way out (continue with offset, edit_lines or write the whole file). Only the very next attempt gets it.
- Unverified with the real model: it depends on how Nemotron reacts to the notices.

## Reading files and the token budget
- `read_file` reads by character (`offset`) or by line (`start_line`, `end_line`; the lines come numbered). Every part of a long file says where to continue, and the total number of lines.
- When old tool results are shrunk to save space, the stub now names what was shrunk (for example the file and the part read) and says how to read less next time, so the assistant does not read the whole file again.
- At about 80% of the task's token budget the assistant is told once to finish the main change and write its final answer; at about 92% the task stops with a summary, so the summary call still fits inside the budget.
- Arguments sent as text with raw line breaks or Python quotes are read; one edit split into pieces is joined; text that is cut off gets a message that says what to do.
- `app_data_check` works without `content.seed.json`: it checks the app's own SQLite content tables (empty tables, rows no page shows).
- Defaults: context 64000 tokens, shrink at 48000, tool result 12000 characters. Models with a large context should be set higher in Admin.

## Home page (site.py, web_ui/js/home.js, site_admin.js)
`site.py` validates and stores the public Home page settings (brand, menu with dropdowns, hero, footer, text pages) in `<data_dir>/site.json`; `/api/bootstrap` returns them to everyone, `GET/PUT /api/admin/site` and `POST /api/admin/site/reset` are admin-only. Links are limited to `home`, `build`, `page:<slug>` (the page must exist) or http(s)/mailto/tel; slugs cannot be names the app uses. `app.js` routes by hash: `#/home` and `#/page/<slug>` render the Home page, workbench hashes (`#/chat`, `#/files`, ...) need an account, `#/login` shows sign-in. The workbench is built once per sign-in and re-entered from Home.

## Account features (recovery.py, google_login.py, avatars.py, web_ui/js/avatar.js)
- `recovery.py`: reset links from the configured public URL only (never the Host header); token hash stored, single use, 30 min; per-IP 10/h and per-user 3/h; only verified-email, non-admin accounts get mail. `POST /api/auth/forgot`, `/api/auth/reset/check`, `/api/auth/reset`.
- `google_login.py`: OAuth code flow with PKCE and a state cookie (`gl_state`). Matching order: `users.google_sub`, then a local account with the same *verified* e-mail, else a new account (honors `allow_registration` and the sign-up limit). Config: `google.client_id`, `google.api_key` (the secret; masked in `/api/admin/config`).
- `avatars.py`: Pillow decode, 256 px square, WebP, private per user (`/api/account/photo`). `user_view()` adds `plan` and `photo` to the user object in bootstrap/login/register.
- `app_look.bounded()` replaces `asyncio.wait_for` for browser work: a stuck browser no longer holds the deadline.
- Tests: `tests/test_account_features.py` (API), `tests/e2e/test_account_screens.py` (browser).
