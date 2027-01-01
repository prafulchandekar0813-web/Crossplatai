# Agent Workbench

A self-hosted AI assistant that plans a task, hands parts of it to worker agents, writes files into a private
workspace, and shows you every step while it happens. It talks to any OpenAI-compatible model server
(SGLang, vLLM, Ollama, LM Studio, OpenRouter, OpenAI).

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env        # set OPENAI_BASE_URL and OPENAI_MODEL
python server.py
```

Open http://localhost:8080. On first start a random admin password is printed **once** in the terminal
(username `admin`). Set `ADMIN_PASSWORD` in `.env` to choose your own. Everyone else creates an account on the
sign-in page; turn that off under Admin → Limits → Accounts once your users have signed up.

You can also set the model in the browser: Admin → Model → "Save and test connection". The test tells you whether
the server supports tool calling, which the assistant needs for files, search and workers.

No model server handy? `python -m tests.fake_llm` starts a scripted fake on http://127.0.0.1:9099/v1.
Prompts containing "build", "loop", "remember", "kb" or "slow" show the different behaviours.

## What you see in the UI

* **Chat with a live activity view.** Each task shows a timeline: thinking, plan, tool calls, and one coloured lane
  per worker agent. Click a step to see its exact arguments and result. The right panel shows agents, how close
  each is to its limits, files written and token usage.
* **Stop** cancels a running task at any point. Closing the tab does not: the task keeps running and you can
  reopen the chat to watch or read the result.
* **Files**, **Memory** and **Knowledge base** pages, and an **Admin** console (model, limits, instructions,
  web search, users, maintenance). Settings set by environment variables are shown as locked.

## Configuration

Precedence: environment variable > `config.json` (written by the Admin console) > defaults. Secrets are never
returned to the browser. Common variables: `OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_API_KEY`,
`ADMIN_PASSWORD`, `SEARCH_PROVIDER` (`searxng` or `brave`), `SEARCH_BASE_URL`, `SEARCH_API_KEY`,
`ALLOW_REGISTRATION`, `DATA_DIR`, `HOST`, `PORT`. See `.env.example`.

## App preview

When the assistant builds a web page or app (plain HTML, CSS and JavaScript), a **Preview app** button appears under
its answer, and the sidebar has a **Preview app** entry. The window shows the app at phone, tablet or desktop size
(with rotate, reload and open-in-new-tab). Previews run in a sandbox with no access to your session or the API, via
short-lived signed read-only links. Only static files are served: **server code (Flask, Node and so on) is saved but never
executed**. Running arbitrary generated code safely needs a container sandbox, which this project does not include.

## Editing files

Besides `write_file`, the assistant has `patch_file`: exact-text replacements applied to an existing file, all or nothing,
so small changes don't mean rewriting (and risking) the whole file. `edit_lines` changes specific lines by number
(replace, insert or delete); the assistant reads the file with `line_numbers` first, and all changes in one call apply together. `insert_text` adds new lines or a paragraph at the start, the end, or next to a
line number or a piece of text, and touches nothing else.

## Downloading your work

Files has **Download everything (.zip)**, and every folder has a download icon and a delete icon (with a confirmation).
Symlinks are never followed.

## Running apps: the assistant's command line (bash)

With **Give the assistant a command line** switched on (Admin > Apps, or `SHELL_ENABLED=true`) the assistant gets a `bash` tool. Each chat has its own
**temporary environment** (a private home folder, tmp, logs and Python venv under `data/shell_envs/`), while commands start in your project folder, so
the files it writes are the files it runs. The environment is thrown away when the chat is deleted, when it has been idle for six hours, and on every restart.

It can install packages (`python3 -m venv ~/venv && pip install flask`), run and test code, and start the app in the **background** on a port from `$PORT`.
**Preview app > Run app** then shows the running app (phone / tablet / desktop frame, log view, countdown); ask for changes and run again. When you're happy,
**Looks good, build it** sends that folder to Build app; if you're not, nothing is built. Sub-agents (up to four per user) use the same tool in the same chat environment.

- **Block-list check** (`shell_guard.py`): every command is checked first. Refused: privilege escalation, system and account changes, killing processes, raw network
  tools and remote shells, download-and-run, private-network fetches, `rm -rf` of everything, paths outside your project or the chat's home, background tricks (`nohup`, `&`),
  nested `bash -c` / `eval` / `$( )` hiding any of these. **This is a safety net, not a sandbox**: a program the assistant writes and then runs can do whatever the operating-system user can.
- **Isolation** is the real protection, in two levels:
  - *bubblewrap* (`apt install bubblewrap`): the command sees only the system's read-only folders, your project and the chat's home, not the server's settings or other users. Recommended.
  - *basic* (no bubblewrap): scrubbed environment (the server's keys and passwords are not passed on), CPU / file / process limits, own process group, time limit, but **it can read anything the server's user can**.
    It is refused when the server runs as root, and otherwise only works after an admin ticks **Allow it without bubblewrap isolation** (trusted users only). Run the server as a dedicated low-privilege user.
- Limits: 120 s per command, 20 KB of output, one background app per chat, three per server, stopped after 30 minutes (all adjustable). Running apps listen on 127.0.0.1 and are only reachable through this server's signed-link proxy, inside a sandboxed frame.
- Internet access inside the environment is on by default (pip needs it); with bubblewrap you can switch it off. Because the environment shares the server's network, an app a user runs can reach other local ports: another reason to run this on a machine you can afford to lose.
- This was tested with real processes in *basic* mode. The bubblewrap command line is generated but was **not run** in the development environment (it has no bubblewrap): try it before relying on it.

## Build app and Manage app

Two kinds of app (Build app has a switch):

- **Web link**: upload a front-end zip (`index.html`); customers open `/a/<app id>/` and can add it to their home screen.
- **Android / Windows app**: you give a name, an optional logo and an optional backend project zip (any Python web app, for example Flask). The server never runs it for customers and never packs it into the app. You host the backend on a platform you choose; the Android and Windows app is a branded shell that opens its https address. You can create it from the preview ("Looks good, build it") or from Build app by uploading a zip.

Each app gets an **app ID and a password (shown once)**. **Manage app** (App ID + password) is the app's admin dashboard: products (title, price, description, picture, in stock), heading, accent colour, announcement, **app address**, usage, the **Inbox** of orders and messages sent from the app, **Update**, "Your own app" (build and download the Android and Windows files), "Hosting" (deploy, data location, keys), and "Change the app itself" (name, logo, backend files, higher version).

**Update button and cool-down.** Edits in Manage app are drafts. **Update** publishes them: for 60 seconds installed apps keep getting the old version and show "Updating app, wait or reopen in about a minute", then switch.

**Usage numbers.** Each install makes a random id; the server keeps first/last seen, open count, app version and platform (Android or Windows), never an IP or name. The dashboard shows devices, active today / week / month, opens and the split by version and platform. They are devices, not people.

**Inbox.** The backend (or the shell) sends orders, contact forms and sign-ups with `Client().submit("orders", {...})`; flat JSON only, 8 KB each, 30 per device per hour, 5000 per app. The owner reads them under Manage app, marks them done or deletes them.

**Preview before building.** The assistant runs the app for real in the chat's temporary environment (Preview > Run app) at phone, tablet and desktop size. Without the bash tool it writes `preview/index.html`, an HTML mock.

## Web search

Set `SEARCH_PROVIDER=searxng` and `SEARCH_BASE_URL` to **your own** SearXNG; see `searxng/README.md` for a ready-made
configuration. Public instances (searx.be and others) block scripts, so they will not work.

### Page scraping (Olostep, free tier)

Links in the user's message are opened for them before the model answers (`read_url`, recorded as the model's own tool call), `read_url` falls back to the page scraper by itself when a page cannot be read plainly, and before sizeable code is written the assistant is made to open the one most important documentation page in full (`READ_NUDGE`). `scrape_page` reads a page through Olostep when `read_url` cannot (JavaScript pages, sites that block plain downloads). It only exists when the server has `OLOSTEP_API_KEY` (environment only, never stored) and Admin > Limits > "Page scraping" is on. Because the free plan allows 500 requests a month, every call is counted in the database *before* it is made; the tool switches itself off at `scrape_monthly_limit - scrape_reserve` (450 by default) until the next calendar month, and also stops at `scrape_user_daily` (5) per user and `scrape_task_limit` (2) per task. Failed calls are refunded, repeat reads of a long page are served from a 10 minute cache for free, and the assistant is told it is a last resort. The count is kept by this server: if the same key is used elsewhere, lower `scrape_monthly_limit`.

Searches run one at a time, at least `search.min_interval_seconds` (1.5 s) apart, and the same query is answered from a 10-minute cache. When the provider answers 429 or a server error the search waits (it honours Retry-After) and tries again `search.retries` times; with several SearXNG addresses (separated by spaces) the next one is tried when one is busy or returns nothing, and the one that worked is used first next time. An empty answer says which engines were down (for example "google CAPTCHA") and tells the assistant to use fewer, plainer words or `read_url` a known page. Public SearXNG instances often block servers like Render: use your own instance or Brave's free API key for dependable results.

## Knowledge base

All knowledge lives in one place, `data/knowledge_base/`: `shared/` (documents admins add) and `users/<name>/`
(each user's private documents, limited by Admin → Limits → "Knowledge-base storage per user", 50 MB by default).
Users see and manage only their own documents. Admins' shared documents are never listed to users and their file
names are hidden in results, but the assistant can still search them for everyone.

## Safety model

* Passwords hashed with scrypt; sessions are HttpOnly, SameSite=Strict cookies (or Bearer tokens); cross-site
  requests are rejected; login attempts are throttled; CSP and other security headers on every response.
* Each user has an isolated workspace. Paths are resolved and checked against the workspace root (symlinks and
  `..` are rejected), with a per-file size limit and a per-user quota. Users can only see their own chats,
  memories, files and runs.
* Each agent has its own circuit breaker: reasoning rounds, tool calls, repeated identical calls, consecutive
  failures, delegations and a wall-clock limit. When one trips, the agent is asked for an honest summary of what
  was and was not finished.
* `read_url` lets the assistant open public web pages and PDFs (a GitHub repo address returns its README). It refuses
  anything that resolves to a private, local or cloud-metadata address, including after redirects.
* Tool output is treated as data, never as instructions. Model failures are reported as errors; nothing is
  silently faked.

## Tools the assistant has

File tools (`write_file`, `read_file`, `patch_file`, `edit_lines`, `insert_text`, `list_files`, `search_files` (find text before reading whole files), `delete_file`, and the batch tools `patch_files`, `write_files` and `move_file`), `library_search` (saved, checked projects first, then `github_search`), `check_app_name`, `bash` and `stop_app` (preview only), `web_search`, `read_url`, `scrape_page` (metered, see below), knowledge base, memory, sub-agents and **`check_build`**: a pre-flight check of the project folder that reports a missing start file or `requirements.txt`, a missing `PORT` setting, keys written in code (never echoed back), root-relative web addresses, a missing `.env.example`, `debug=True`, and a home-made `/admin` page that Manage app already replaces. The assistant is told to run it before saying an app is ready.

**Paths and moving.** A path that is slightly wrong (`app.py` for `shop/app.py`, a leading `workspace/` or `./`) still finds the file when exactly one matches, and the answer names the real path; otherwise the error lists close matches. `move_file` moves or renames a file or a whole folder, into or out of folders, and never overwrites unless asked. A zip made from a workspace, with the app in a sub-folder next to loose files, is accepted: the project root is the shallowest folder that has `run.json` or a start file.

**Multi-edit tools.** `patch_file` takes many `{old, new}` edits at once and applies all or none; if `old` differs only in indentation or trailing spaces it still matches (and the replacement is re-indented), Windows line endings are handled, and a miss names the closest line. `patch_files` patches up to 20 files in one call, checking every file before writing any. `write_files` creates up to 20 files at once (sizes and quota checked first). `insert_text` accepts an `inserts` list for several insertions in one file; all positions refer to the file as it was. `edit_lines` takes many line ranges at once.

Edit tools accept the usual model slips: `edits` or `changes` sent as a JSON string or as one flat edit (`path, old, new`), numbers sent as text ("12"), `file_path` for `path`. These are corrected before the arguments are checked.

## Branded native apps (Android and Windows) through GitHub Actions

Each app can get its own APK and Windows build with its own name, logo, colour and package ID. The server compiles nothing: it starts a GitHub Actions workflow in a repository you own, follows it, downloads the result and offers it in Manage app > "Your own app".

What the built app is: a small Flutter shell (`llm_agent/shell_template/shell`) that asks this server for the app's settings (heading, colour, announcement, update notice with the 1 minute cool-down, **app address**) and shows the owner's app at that address in a WebView. The owner hosts the backend wherever they choose and sets the https address in Manage app; changing it, the heading or the colour needs no rebuild. A rebuild is only needed for a new name, icon or package ID, or a new shell version.

Set-up (once):
1. Admin downloads `/api/admin/build-repo.zip` (signed in as admin), puts its contents in a new **private** GitHub repository, branch `main`.
2. Creates a fine-grained token for that repository only with "Actions: read and write" and sets it on the server as `BUILD_GITHUB_TOKEN` (environment variable; it is never stored in config.json).
3. Sets Admin > Limits > Build repository to `owner/repo`, and the server's public address to an `https://` address (the built app calls it).

Limits: `builds_per_app_per_day` (default 3), one build per app at a time, builds time out after 2 hours, finished files are kept by GitHub for 7 days and by the server until the app is deleted. The APK is signed with Flutter's debug key (installs by hand; Google Play will not accept it, so the owner must re-sign with their own key). The Windows build is a single `Setup.exe` made with Inno Setup (installs for the current user without asking questions, adds Start menu and desktop shortcuts and an uninstaller); the program is unsigned, so SmartScreen warns on first run. Windows builds made before the installer existed stay downloadable as zips. The package ID is permanent for the app's identity. **None of the Flutter shell or the workflow has been built or run by the author**: expect to fix the first run (the `flutter_inappwebview` Windows support and the generated Android settings are the likeliest places). Each build runs on GitHub's machines with only the validated values listed in the workflow; the shell contains no keys.

Every screen of the built app that waits (opening, waking a sleeping server, updating, cannot connect) shows the owner's chosen logo with a short opening animation and a fixed footer, "Powered by <system name>". The name is Admin > Limits > Plans/Accounts > System name; the app refreshes it from the server each time it opens, and the build bakes in a first copy. The footer is part of the shell, so the owner's settings cannot remove it. While the owner's page loads (for example a hosted backend that is waking up) the same screen stays over it, so there is no blank white screen. Updating an existing app needs the new `main.dart`, `splash.dart` and `.github/scripts/prepare.py` in the build repository and a rebuild.

## Accounts, plans and payment

Everyone signs up on **Free**; the administrator account counts as Master. Open the account menu (the name at the bottom left) for **Profile**, **Subscription** and **Logout**.

| Plan | Chat, code, preview | Build / Manage app | Limit |
|---|---|---|---|
| Free | yes | no | `free_daily_tokens` per day (default 50,000); when they are used, chat pauses for `free_cooldown_hours` (8) and then a fresh allowance starts |
| Pro | yes | yes | `pro_apps_per_month` (5) distinct apps built or managed per calendar month; opening an app already counted this month is free; no token limit |
| Master | yes | yes | none |

Pro and Master are monthly (30 days) or yearly (365 days); prices are Admin settings (`price_pro_monthly` ... `price_master_yearly`, default placeholders in rupees, `plan_currency`). An expired plan falls back to Free. The administrator can also set any user's plan in Admin > Users (no end date). Tokens are what the model reports (prompt + completion); when it reports none, about 4 characters a token is assumed. A task already running is never cut off: it may end a little over the allowance, and the pause starts then.

**Profile**: name, phone number, e-mail. Verifying the e-mail sends a 6-digit code (valid 10 minutes, 5 wrong tries, one code a minute, five an hour) by e-mail, as a styled HTML message. Pick one way to send, set on the server: **Brevo** (HTTPS; works on Render's free plan, which blocks SMTP): `BREVO_API_KEY` and `MAIL_USER` (a sender address verified in Brevo); **Resend**: `RESEND_API_KEY` and `MAIL_FROM`; or **Gmail** with a Google app password: `MAIL_USER` and `MAIL_APP_PASSWORD` (needs open SMTP ports, so not on Render's free plan; the error says so). Changing the address makes it unverified again.

**Payment** uses Razorpay Payment Links: the user pays on Razorpay's own page, then the server asks Razorpay whether that link is paid (and for the right amount) before granting the plan; nothing the browser says is trusted, and confirming twice never adds time twice. Set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` (environment only). The server's public address must be https for Razorpay to send people back to the site; without it they use "I have paid: check my payment". There is no webhook, so someone who pays and closes the browser must press that button (or the administrator sets the plan by hand). Not run against the live Razorpay service by the author.

## Pictures: upload, and the system fits them

Product pictures and app logos are uploaded, not pasted. Any PNG, JPG, WEBP or GIF up to 10 MB is accepted and `imagefit.py` makes it fit instead of refusing it: phone photos stored sideways are turned upright, hidden data such as GPS position is removed, product pictures are shrunk to 1200 px on the long side and saved as WEBP (a strip longer than 3:1 is trimmed to 3:1 so it cannot break a layout), and a logo becomes a 512 × 512 PNG, cropped to the middle by default or kept whole with padding when "Keep the whole picture" is ticked. Needs Pillow (in `requirements.txt`).

## Your users' data, accounts and keys

This platform does not store an app's end-user accounts, passwords or data; the app keeps them itself (passwords hashed). The assistant is told to ask the owner once where they want them (their own database or sign-in provider, or a local SQLite file for a simple app), to write the code against that choice behind a thin data layer, to read every address and key from environment variables, to ship a `.env.example` with dummy values, and to use dummy sample data in the preview. It suggests established services (hosting, database, sign-in, storage, payments, email; the list is `llm_agent/providers.py`) and, when web search is on, checks current availability and pricing first. They are suggestions, not endorsements.

**Preview > Connections.** While previewing, the user can set names and values (API address, test keys) for that chat. They are passed to the running preview app as environment variables, kept on the server next to the chat's temporary environment (file mode 600, deleted with the chat), never put into a build kit, never shown to the assistant, and secret-looking values (KEY, SECRET, TOKEN, PASSWORD) are never sent back to the browser. Anyone with access to the server's disk can read them, and in basic isolation mode the preview app's own code can too, so use test keys. System names (PATH, HOME, PORT, LD_*, PYTHON*, proxies...) are refused. The real keys are set where the owner hosts the app. After publishing, the look and content are still editable from Manage app.

## Manage app adapts to the app (content layout)

Every app describes what its owner manages in `manage.json` at the project root, written by the assistant: sections (Products, Bookings, Posts, Menu...) each with fields (`text`, `longtext`, `number`, `money`, `date`, `yesno`, `choice`, `image`, `link`). Manage app builds its tabs, lists and forms from it, so a booking app shows Bookings and Services, not Products. The owner can add, rename, reorder and remove sections and fields in Manage app (Customise sections); their layout is never overwritten by a later upload, and saved entries keep all their values, so changing a layout loses nothing. Apps without a file, and apps built before this, keep the old shop fields. Customers' apps read the same fields through `workbench_client` (`Client().sync("<section>")`); what customers send still goes to the Inbox. Code: `content_schema.py` (validation, no database), `apps.py` (storage, snapshot), `web_ui/js/content.js`. `check_build` validates the file and warns when the code reads a section that is not in it.

## Hosting users' apps (one container per app)

Each app's backend runs on this server in its own container; the owner presses **Deploy** under Manage app > Hosting and the app's address is filled in automatically (installed apps pick it up from the catalogue, no rebuild). Apps sleep after `hosting_idle_minutes` and wake on the next visit.

* **Runtimes** (Admin > Limits, or `HOSTING_RUNTIME`): `off` (default), `docker` (production), `process` (testing only: no isolation, refuses to run as root unless `HOSTING_ALLOW_ROOT_PROCESS=1`, for a throw-away test server such as a free Render instance, which cannot run Docker).
* **Container limits:** read-only filesystem, private writable `/data` volume (`DATA_DIR`), `/tmp` in memory, all capabilities dropped, no-new-privileges, non-root user, process/memory/CPU limits, restart on failure (3), port published on 127.0.0.1 only. The server needs the Docker CLI and daemon; the app's own network access is not restricted by default (`hosting_network` lets you attach a network you control).
* **Data:** the owner chooses *a database on our server* (files in the app's volume; we do not read it, but backups and privacy duties are yours as host) or *their own provider* with keys they save once.
* **Provider keys:** AES-256-GCM, random 96-bit nonce per value, bound to app id and key name (a copied ciphertext does not decrypt elsewhere). The master key lives only in the environment: generate one with `python -m llm_agent.vault` and set `SECRETS_MASTER_KEY`; to rotate, set the new key there and the old one in `SECRETS_MASTER_KEY_OLD` until values are re-encrypted. Without it, saving keys is refused. Values are write-only (the API returns names only), never logged or audited (names only), scrubbed from logs shown to the owner, passed to the container through a mode-600 env file that is deleted straight after start, and never on a command line. Anyone who can read the server's environment *and* database can decrypt them: protect the host.
* **Public addresses:** with `hosting_domain` set (wildcard DNS and certificate needed) each app is served at `https://<app id>.<domain>/` with full browser features. Without it, test addresses `/live/<app id>/` are used; those pages run in a sandboxed frame, so cookies and browser storage of the app do not work there.
* **Not run for real in development:** the Docker commands are covered by tests with a recorded runner, and the flow end to end with a real process; a real `docker build/run` has not been exercised.

## Reporter agent (misuse reports for the administrator)

A separate agent, the **Reporter**, has no tools and cannot act on anyone. It records what each user typed to the assistant, commands the safety block list refused, apps they built and suspensions (never the assistant's replies or file contents), and every `reporter_interval_minutes` (default 60) writes **one markdown report per user** with new activity: risk level (none/low/medium/high), what the user seems to be trying to do, the concerns with quotes, and the activity list. Risk is decided in two layers: fixed rules (`signals.py`) set a floor, and a model review may raise it but never lower it, so text that tries to talk the reviewer round does not hide misuse. User text is shown only in code spans and wrapped as untrusted data for the model. Without a configured model the rules still run.

Admin → **Reports**: highest risk first; mark reviewed, dismiss, download `.md`, delete, or **Suspend user** (signs them out, stops their apps, blocks login until restored; also under Users). Settings under Limits: on/off, interval, retention (default 90 days; records and reports older than that are deleted). The sign-in page tells users this happens. Deleting a user removes their activity records but keeps already-filed reports until retention expires. Rules are keyword based: expect some false positives and misses, so read the quotes before acting.

## Layout

```
server.py                 entry point
llm_agent/api.py          HTTP routes, auth guard, security headers
llm_agent/settings.py     layered config, validation, secret redaction
llm_agent/auth.py         accounts and sessions (suspend)
llm_agent/plans.py        Free / Pro / Master limits, token allowance, app quota
llm_agent/profile.py      profile and e-mail code verification (mail.py sends it)
llm_agent/payments.py     Razorpay payment links
llm_agent/audit.py        activity records the Reporter reads
llm_agent/signals.py      misuse rules (risk floor)
llm_agent/ci_build.py     branded native builds via GitHub Actions
llm_agent/shell_template/ Flutter shell + workflow for those builds
llm_agent/connections.py  preview connection settings (env vars)
llm_agent/providers.py    trusted service suggestions for the assistant
llm_agent/builders.py     recognises the Python framework of a project
llm_agent/core/           agent loop, orchestrator, run/event log, LLM client, prompts, reporter.py
llm_agent/tools/          registry, workspace files, knowledge base (BM25), web search
llm_agent/memory/         chat history, facts, summaries, expiry
llm_agent/circuit_breaker/, llm_agent/context/
llm_agent/web_ui/         vanilla ES modules, no build step
tests/                    ~160 tests (pytest, fake model)
```

Run the tests with `python -m pytest`.

## Event stream

`POST /api/sessions/{id}/chat` returns server-sent events; `GET /api/runs/{id}/events?after=N` replays and
follows a run. Types: `run_started`, `queued`, `agent_queued`, `agent_started`, `llm_start`, `llm_end`,
`assistant_note`, `plan`, `tool_start`, `tool_end`, `file_changed`, `memory_saved`, `context_compacted`,
`context_summarised`, `warning`, `breaker`, `agent_finished`, `final`, `run_finished`.

## Known limits

* Hosting with Docker, the Flutter shell, the GitHub build workflow and Olostep were written against their documentation and tested with fakes; run each once for real before relying on it.
* Web search (SearXNG, Brave) and the optional Docling extractor are implemented but were **not tested against live
  services**; the rest is covered by tests and a browser walkthrough with the fake model.
* Runs live in the memory of one server process. Restarting loses a running task (its saved chat remains), and
  you cannot run several server processes behind one database.
* Run activity logs expire after `memory.ttl_days_transient` days; chats and memories do not.

## Research, safer editing and no tool loops

The assistant is told to look up trusted sources (official docs, current versions, design references) with `research_web` (search, read the best pages and return the matching passages in one call), `web_search` and `read_url` before it builds, and the agent loop reminds it once per task, without counting it as a failure, if it is about to write a sizeable amount of code with no lookup yet (needs a search provider in Admin settings). `patch_file` is more forgiving: when the text is not found, a single block that is at least 93% alike and clearly the best match is edited anyway (with a note saying so); otherwise the error shows a numbered window of the real lines to copy from, and says not to retry the same text. An identical tool call made again (same tool and arguments, nothing changed in between for file tools) is answered from `circuit_breaker/call_cache.py`: it does not count toward the tool-call limit or the failure streak, carries a "you already did this" note, and only a run of repeats with no new work in between trips the loop guard. bash, planning and delegation calls are never cached.

## Long tasks: waiting, checkpoints and budgets

A busy model no longer ends a task. When the model answers 429, overloaded (502/503/504/529) or cannot be reached, the task waits (10 s, 20 s, 40 s, up to 90 s, with jitter) and sends the same request again, showing "Waiting N seconds because..." in the trace (`core/patience.py`); a plain 500 is still an error. A request that is too long for the model's context shortens older tool output once and retries. When an agent runs out of reasoning rounds or tool calls while it is working (not looping, not failing) it saves a **checkpoint**: older tool output is shortened, the allowance is renewed and a notice tells it to carry on (`AgentCircuitBreaker.renew`, `Agent._checkpoint`). Loops and repeated failures still stop the task. Admin > Limits: time limit per task (default 30 min, waiting included), checkpoints (5), longest wait (10 min), token budget per task (1.5M, 0 = none). Stop works at any time.

## Design process

The assistant starts an app's UI from a real open-source project: `github_search` (permissive licences only), `github_clone` into the project's own folder (zip download, size and path checks, licence and `SOURCE.md` kept). The copy IS the app: see *Copied projects* below. Guides: `skill_files/github-ui.md` and `app-design.md`. `check_build` then reviews the HTML and CSS for the "bare minimum" look.

## Skills, flags, the curator and the Manager role

- **Skills** are short markdown guides (`llm_agent/skill_files/*.md`, plus edits saved in the database). The assistant sees a catalogue and loads one with `use_skill` when it needs it. Built-in ones cover app design, design.json, editing files and playbooks for shops, bookings, menus and delivery.
- **Flags** let the assistant note a generic gap ("the shop playbook has no stock counts"). Notes are scrubbed of personal data, kept 30 days and only collected from users who keep "Help improve the assistant" on (Profile; on by default, one switch to turn off; the administrator account is always on). Plain counters (tool success/failure, design checks, task outcomes) are stored the same way.
- **The curator** is an assistant run with no tools. It reads only flags and counters (never chats, files, memory or app data) and drafts skill edits. Nothing goes live until the administrator or a Manager approves it in **Review**.
- **Manager** is a role the administrator gives or removes in Admin > Users. Managers get the Review page (proposals, flags, skills, numbers). They cannot see chats, files, keys, settings, plans or billing.

## Notes, your own skills, and reading the web

- **Notes** (Memory page): ask the assistant to "save this conversation as notes", or pick a chat and tap "Write it up as notes". Notes are private; the assistant sees only their titles and opens one when it matters.
- **Your skills** (Memory page): write your own short instructions (for example how you like text written) or import a `.md` file with `name:` and `description:` at the top. Only your assistant uses them; one with the name of a shared skill replaces it for you.
- **GitHub and research**: `github_search` / `github_clone` start an app's UI from a permissively licensed open-source project (set `GITHUB_TOKEN` on the server for a higher search limit); `research_web` answers a question in one call.
- **Reading the web**: `read_url` gives clean text (headings, lists, tables, code), uses the data JavaScript pages ship with, falls back to an archived copy when a site blocks readers, reads GitHub files, and can return a page's links. Search works with no setup (DuckDuckGo) and uses it as a backup for SearXNG/Brave.

See `SYSTEM.md` for how everything fits together, how it fails, and how to change it.

## Copied projects (GitHub), data, and the protected admin
**Copy, scan, read, change in place.** `github_clone` first runs `repo_scan.py` (fixed rules: download-and-run, reverse shells, miners, decode-and-run, key theft, container escape, install scripts, hidden characters) and then `repo_review.py` (the model as a tool-less reviewer; it can only raise the verdict). *Blocked*: nothing is copied and the assistant takes the next result. *Warn*: nothing is copied until the user's own chat message says "run anyway" (`repo_approval.py`: the server records it from the user's message, the assistant cannot approve). A clean project is saved once in the shared library and unpacked in the user's private workspace with `SOURCE.md` (see *one place* below). Then `analyze_project` reads the whole project (framework, start command, database, admin, content, settings) and writes `PROJECT.md` with a marker; until then the file tools refuse to edit that folder (`project_gate.py`). The assistant keeps the repository's framework and structure and changes it in place. It can run the original and the changed project in the shell sandbox (`bash` with `background=true`, shown in Preview app > Run app).

**Ready gate.** For a project that has `SOURCE.md`, *building* the Android/Windows apps and *hosting* stay locked until `readiness.py` passes: analysed, scan not blocked, hostable, `check_build`, start command and PORT, `data.json`, admin protected (or content managed through `manage.json`), licence kept, and the project started in the sandbox with these exact files (a fingerprint recorded by the server; skipped when no sandbox is available). `check_build` shows the same list. Advice items (credit on an About screen, content still in code while Manage app exists) do not block.

**Where an app's data lives** (Manage app > Hosting). *On our server*: always one SQLite `.db` file (`app.db`) in the app's private data folder, nothing else is offered locally. *Own online database*: any provider that gives an address (Supabase, Neon, Aiven, RDS, Cloud SQL, PlanetScale, Atlas, Upstash, Redis Cloud, Turso) or a Firebase key file; stored encrypted, handed to the app as `DATABASE_URL` (`REDIS_URL`, `FIREBASE_SERVICE_ACCOUNT`) with `DATABASE_ENGINE`, tested before saving (well formed and the host answers; the login is checked by the app). The assistant asks the question in chat and writes `data.json`; the owner can change it in Manage app. Switching does not copy existing data. `backups.py` backs up each app's data folder (the .db file) daily (the app pauses for seconds), keeps 30 days, with Back up now / Restore. Copy the `backups` folder off the server for protection against a lost disk. Needs `SECRETS_MASTER_KEY`.

**One place for the original (`overlay.py`).** The repo lives only in the library. The user's workspace holds the working tree (it has to run there), but every file still identical to the library is remembered in `.base.json` and is left out of the user's Files list, their storage quota and what the Files screen shows; a file appears as the user's own as soon as it is edited, and the assistant is told to open and change only the files the request needs. Folder downloads and Preview/Build still use the whole project.

**Shared repo library.** Every project the assistant copies is checked, then kept once on the server in `data/repo_library/<category>/<owner--name>/` (outside all user files; the assistant picks the category). The next user who needs it gets the saved copy without contacting GitHub (the fixed safety rules run again each time). A user's app gets its own copy in their workspace; edits never touch the original. Blocked projects are never saved. The administrator sees the tree under Admin > Repo library, can add a project (same download and safety check, saved only if clean), add a category, list a project's files, and delete projects or categories.

**Protected admin.** An app's admin pages (`/admin`, plus anything listed in `admin.json`) are never served on its public address. In Manage app the owner enters the app id and password and taps *Open admin*; the server issues a 30-minute signed session (`admin_session.py`) and the proxy adds `X-Workbench-Admin: 1` only to those requests, so the app trusts that header instead of its own login (visitors cannot send it; it is removed from public requests). With a hosting domain the session is a cookie on the app's own subdomain; without one (testing) it is a signed path, and pages that need cookies do not work in that restricted frame. There is no admin screen inside the installed app or its public pages. Every copied app must have a real admin inside it, where the owner manages everything inside the app (content, orders, users); if the repository has none, the assistant adds the admin dashboard description and API (see Admin dashboard below; the ready gate requires it). Manage app only deploys, builds and updates versions. **Every app with a backend must have an admin**: `check_build`, Build and Update all refuse it until one exists. Manage app does not show the app's content or inbox; they live only in the admin. Open admin asks the running app first (with and without the trailing slash, since a route `/admin` does not answer `/admin/`), and an app never opens empty: it fills its database once with 12 to 20 sample entries the owner edits or deletes in the admin.  if the app answers 'not found' at its admin path, the owner gets a plain message saying the app has no admin yet and to ask the assistant to add it, instead of the app's own 404 page, and the request to build it goes straight to the chat that built the app.

**App names are unique across all users** (case, spaces, punctuation ignored): `check_app_name` for the assistant, enforced by the server on create, build and rename.

**JavaScript projects** (React/Vue/Svelte front ends built with npm and served as files; Express/Next-style servers with `npm start`) are built and run in Docker with install scripts switched off (`hosting.node_plan`, `node_dockerfile`). PHP, Ruby, Go and Java projects are refused with a clear reason.

**Admin dashboard (what Open admin shows).** Open admin shows only a dashboard to manage the app, like a professional app's back office: lists, add, edit, delete, search, and picture/video/file upload; nothing of the customer app. The platform draws it (`web_ui/admin_app.html`, served at `/admin-app/<app id>/<session>/`); the assistant writes no admin pages. It writes `admin.json` (collections and fields: text, longtext, number, price, toggle, select, date, url, color, image, video, file) and a small JSON API in the app (`GET/POST /admin-api/<collection>`, `PUT/DELETE /admin-api/<collection>/<id>`) guarded only by the `X-Workbench-Admin` header. `/admin-api` is never reachable on the public address. Uploads are stored by the platform (`data_dir/app_media/<app id>/`, limits 8 MB pictures, 150 MB video/audio, 500 MB per app; no html or svg) and served at `/media/<app id>/<file>`; the app stores the returned address. Sample rows (flag `sample`) show a Sample tag and a *Delete all samples* button. Projects that bring their own admin pages (no `collections` in `admin.json`) keep using them through the older path.

**Draft and Publish.** What the owner changes in the dashboard is a draft. The *Publish* button (top of the dashboard, with an *Unpublished changes* mark) calls the app's `POST /admin-api/_publish`, which copies the draft over what customers see; `GET /admin-api/_publish` says whether changes are waiting. The assistant builds the app with two copies of the content (admin reads/writes the draft, customer pages read only the published copy, from the database on every request), and the first-start sample entries go into both so the app is never empty. An app without these routes gets a plain message asking the assistant to add publish.

**Edit design (Android and Windows).** The admin dashboard has two tabs: *Edit app* (the content) and *Edit design* (the look). Each platform has its own design, chosen with an Android / Windows switch; the canvas takes that platform's screen size (Android 412 wide, Windows 1000 wide). A design is data (`designs.py`): a theme (colours, roundness, font) and pages; a page has a fixed top bar and elements placed freely on a scrolling canvas, with position and width in percent of the screen width (so it fits every phone) and top and height in pixels. Element types: text, button, picture, video, swipe banner, chips, box, product list (one card design repeated for every item the app's public list returns), coupon pop-up (shown once per visitor), and "app part" (interactive things the app itself provides). The owner taps an element, drags it (centre and edge snapping with a guide line), resizes it with the corner handle, nudges it with arrow buttons, edits its settings, duplicates or deletes it, adds elements, adds pages (shown in the bottom tabs on Android or the sidebar on Windows), and changes the theme. A page that exists on one platform only shows a warning with a one-tap *Add to the other platform*, and Publish asks before releasing such a mismatch. Edits autosave as a draft; **Publish** releases content and designs together. The app draws its screens with the shared renderer `web_ui/design/render.js`, which the platform serves at the app's own address (`__wb/render.js`, `__wb/design/<platform>.json`, published design only); the app keeps only behaviour (`WB.handlers`, `WB.components`). The assistant seeds a design from `ui.android.json` / `ui.windows.json` (skill `design-kit`); once the owner has edited, a new project file never overwrites the design.

**Content the platform keeps (why edits and starter content now always reach the app).** A collection in `admin.json` with `"store": "platform"` is stored by the platform (`content.py`, tables `app_content`, `app_content_seeded`), not by the app. The dashboard writes drafts there; **Publish** copies them to the published copy; customers read only the published copy at the app's own address, `__wb/content/<collection>.json` (works even while the app is stopped). The assistant's `content.seed.json` supplies 12 to 20 starter entries per collection, loaded once (marked *Sample*, published at once, never brought back after the owner deletes them). Values are checked against the declared field types (numbers, choices, colours, web addresses; unsafe addresses are refused). Collections with `"store": "app"` (or no key) stay in the app, for its own data such as orders, through its `/admin-api` routes. When every collection is platform-kept, Open admin needs no running app. Design lists use `/__wb/content/<name>.json` as their source. Older apps keep working as before; to get this, ask the assistant to move the app's content to the platform store.

**The assistant checks what the owner will really see (`platform_check.py`, run inside `check_build`).** The assistant cannot see the deployed app, so it used to say "added" or "fixed" while nothing changed. `check_build` now reads the project the way the platform will on Update and returns problems with the fix in the sentence, plus `will_show`: the dashboard lists, the starter entries per list and the pages per platform. It catches: an `admin.json` collection or field that is ignored (bad name or type), a missing or empty `content.seed.json` (the app would open empty), starter entries that are rejected, a list reading a collection the platform does not keep or a field that does not exist, a link to a page that does not exist, an app that never reads `__wb/content/<name>.json`, an `index.html` that does not load the renderer, an app-kept collection without `/admin-api` routes, unreadable colours, overlapping elements and empty pages. For apps whose screens are design data, the old HTML/CSS look rules are not applied to the tiny `index.html` (they made the same notes repeat forever); the design data is judged instead. When two checks in a row report exactly the same findings, the result says `unchanged` so the assistant changes the named files or tells the user plainly what does not work. A page the assistant adds later is merged into a design the owner already edited (as an unpublished change; pages the owner deleted never come back).

**Every app gets its own look.** The `design_direction` tool hands the assistant a random layout (8 page structures) and palette (10) with font and roundness; the `design-kit` skill says a reference shows the quality to reach, never the look to copy, and that Android and Windows get different layouts. A user's own request for a look always wins.


## One app model, two tools (apps with screens)

An app with customer screens is one record, `app.model.json`, kept by two assistant tools: `app_view` (reads the real state, problems and what the owner will see) and `app_edit` (applies operations all-or-nothing: `set_app`, `add_collection`, `add_items`, `add_page`, `add_section`, `update_element`, `restack`...). `app_edit` generates the files the platform reads (`admin.json`, `content.seed.json`, `ui.android.json`, `ui.windows.json`, `index.html`, and a small static `server.py` when the app has no backend); the file tools refuse to overwrite them. Sections (hero, banners, chips, grid, categories, rail_grid, cta, info, coupon...) stack themselves and adapt to Android or Windows. Older apps are imported into a model on first use.

**Saving is live at once.** Edits in the dashboard (content and design) reach customers immediately. An owner who wants a check first switches on *Review changes before they go live*; then a Publish button appears. Turning review off releases what is waiting.

**Edit design** (per platform): tap, drag, resize, nudge, duplicate, delete; **Add section** (stacks under the page), single elements, category rail, filter chips that filter a list on the same page (`filter` field), gradient, outline and shadow, undo and redo. The same operations are available to the editor at `POST /admin-app/<app>/<token>/design/ops`.

## Designs (updated)

The Designer and the Managers' design library were removed. The assistant now builds every app's screens itself from the section kit (`app_edit`), starting from `design_direction` so no two apps look alike. The **Manager** role remains for the Review page. Apps built earlier from a Manager design keep working: their screens were copied into the app.

## Latest: layout fixes, cart, and a more careful assistant
Apps now fit the screen (the tab bar no longer leaves it), adapt to text length, have a working cart that sends orders to the owner's dashboard, and look more finished. The assistant writes a brief and asks before building, checks its work (layout measuring, a finish gate, optional screenshots for vision models such as Nemotron VL: switch on "The model can look at pictures" in Admin > Model).

## Latest: developer mode, users, permissions, security, photos
- **Developer mode** (Admin > Limits): the assistant plans like a developer (design note with pros and cons), keeps rules such as coupons and plans as data you manage in the app's admin, and re-checks its work.
- **Users page**: apps with a users table get a Users page in Open admin (promote, free plan until a date, block, delete). Passwords are never shown.
- **App permissions**: Manage app > Build my app lets the owner tick notifications, camera, location, microphone or photos for the Android app. Update the build repository from `shell_template`.
- **Update redeploys**: new backend files saved under Change the app itself go live when you press Update.
- **Security tab** (Admin): failed logins and blocked attempts by IP with approximate location (add the GeoLite2 file), block and unblock.
- **Photos and reviewer** (Admin > Quality): Unsplash or Pexels key for real pictures, and a second reviewer that grades the app.
- **Docker**: see the `Dockerfile` (Chromium for screen checks). Several chats per user can work at once (Admin > Limits).

### Environment variables and database (Manage app > Hosting)
- **Database connection:** choose a file on this server or your own online database (Supabase, Neon, MongoDB Atlas and others), paste the address, press Test connection, then Save database.
- **Environment variables:** a box view lists what the project's `.env.example` and code ask for; edit or add variables, or upload a `.env` file to fill the box. **Save and deploy** stores them encrypted and restarts the app with them. Values are never shown again.
- Saving needs `SECRETS_MASTER_KEY` in the server's environment. Admin > Maintenance can make one.

### Home page (public landing page)
Visitors who are not signed in see a Home page at `/`: the brand (name and subtext) top left, a menu just left of the **Log in** button, a headline with a **Build** button, and a footer. After signing in or creating an account the button becomes a profile icon with a menu (Open workbench, Profile, Subscription, Admin for administrators, Log out). **Build** opens the workbench, asking for sign-in first.
The administrator edits all of it in **Admin > Home page**: the name and subtext, menu items and dropdowns (add, delete, reorder), the headline and button text, simple text pages (a line starting `# ` is a heading, `- ` a bullet), and the footer columns and copyright line. Links may go to Home, the workbench, one of the pages, or an https, http, mailto or tel address; anything else (such as `javascript:`) is refused with the reason. The settings live in `site.json` in the data folder and are read by `/api/bootstrap`. "Reset to default" restores the starting version.

## Testing and measuring

- **Everyday tests:** `python -m pytest -q` runs everything, including the real-browser tests in `tests/e2e`. Those start a real server with the fake model and drive Chromium through Home, sign-up, the chat, the Admin tabs, Manage app and the admin dashboard. They skip themselves where Chromium (Playwright) is not installed. Run only them with `python -m pytest tests/e2e -q`.
- **Scoring the assistant:** `bench/run_bench.py` sends ten standard briefs (café, salon, gym, B2B marketplace, clinic, tuition, store, events, tracker, portfolio) to a running server and scores each run from the assistant's own checks: did it finish, did the build check and the seeded-data check pass, what the independent reviewer scored, and how many failed calls, repeated calls and loop stops it wasted.
  Run it against your real model: `python -m bench.run_bench --url https://your-app.onrender.com --admin-password '...'` (the password only gives a throw-away bench user the Master plan). Results are saved under `bench_results/`; compare two runs with `python -m bench.run_bench --compare OLD.json NEW.json`.
  A run uses real model tokens, and one run per brief is noisy: repeat it before believing a difference of a few points.

## Before real customers use it (production checklist)

- **Isolation is the one thing the code cannot give you on every host.** The assistant's shell and users' hosted apps are only separated from this server's own data when bubblewrap (shell) or Docker (hosted apps) works on the host. The Docker image installs bubblewrap, but many hosts (including Render) do not allow it, and Render cannot run Docker inside the container. Admin > Maintenance shows a red warning whenever the setup is not isolated. Without isolation a script run by the assistant, or a hosted app, can read this server's settings file and database and other apps' data. For real customers, run apps on a host with Docker (`hosting_runtime = docker`), or keep the shell off and host only trusted apps.
- **Backups.** Hosted apps' data is backed up daily (Docker volumes, or the data folder for process-run apps). The platform's own database and settings are backed up daily into `data/platform_backups` (newest 7), and Admin > Maintenance lets you download a copy. Everything lives on the same disk: download copies and keep them elsewhere. Keep `SECRETS_MASTER_KEY` yourself; it is in no backup.
- **Forgotten passwords.** There is no email recovery. Admin > Users > Reset password gives the user a new one-time password.
- **Versions are pinned** in `requirements.txt` to the ones the tests pass with; `.github/workflows/tests.yml` runs the suite on every push.

## Cost: tools and rules load only when the task needs them
Every model call carries the system prompt and the tool list. The orchestrator now starts a task with the core tools and adds packs (`build`, `kit`, `web`, `code`; see `llm_agent/core/packs.py`) only when the request, the chat so far or the workspace looks like it needs them. The model can load a pack with `more_tools`, and calling a tool of an unloaded pack loads it. Workers always get every tool they are allowed.

## Testing an app through its preview link
Apps tested at `/live/<app id>/` or `/run/<token>/` run sandboxed, so their forms are sent with the origin `null`. The platform's cross-site guard covers its own `/api` routes only; the proxies already drop the platform's cookie and authorization before passing a request on. `tests/e2e/test_apps.py::test_a_visitor_can_submit_a_form_in_the_preview_link` submits a real sign-up form through the preview in Chromium.

## Sign-in help, profile photo, plan tag (Forgot password, Google, crown)

- **Forgot password.** The sign-in page has "Forgot password?". It asks for the username or the e-mail the person verified in Profile and sends a link (single use, 30 minutes). The answer is the same whether or not an account matches. It needs a mail provider (Maintenance) and the site address: `public_url`, or Render's own `RENDER_EXTERNAL_URL`. Without mail the page says so and points to the administrator, who can still use **Admin > Users > Reset password**. The administrator's own account is never reset by e-mail.
- **Sign in with Google.** Admin > **Sign-in**: paste the client ID and secret from Google Cloud console (OAuth client, type Web application) and add the redirect address shown on that tab (`https://<your site>/api/auth/google/callback`). The secret never reaches a browser. An existing local account is linked only when its e-mail was verified in Profile; Google must also report the address as verified.
- **Profile photo.** Profile > Add a photo. It is cropped to a square and re-encoded on the server (PNG, JPEG, WebP or GIF, up to 4 MB) and shown only to its owner.
- **Plan tag and crown.** The tag under the name follows the subscription (Member, Pro, Master; Administrator for the administrator). Master, and the administrator, get a crown on the picture. The tag re-reads when the tab is shown again and after Profile or Subscription changes.
- **Docs pages** have Previous and Next arrows, in the order of the Docs menu.
- **Memory notes** can be written and edited by hand (New note, Edit), ask before deleting, and writing a chat up twice updates the same note and says so. Reasoning models that put the answer in their reasoning field are handled, with one retry.
- **Browser deadline.** The screen check now answers at its deadline even if Chromium is stuck and slow to close (it used to wait for it).
