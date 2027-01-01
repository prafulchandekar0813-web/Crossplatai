"""Single shared SQLite connection (WAL) used from async code via worker threads."""
import asyncio
import os
import sqlite3
import threading
from typing import Any, Callable, List, Optional, Sequence

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_flags (      -- generic notes from the assistant about missing or wrong knowledge; no user data, deleted after 30 days
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fp TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,                         -- missing | wrong | outdated | lesson
    topic TEXT NOT NULL,
    tool TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL,
    suggestion TEXT NOT NULL DEFAULT '',
    count INTEGER NOT NULL DEFAULT 1,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'         -- open | used | dismissed
);
CREATE TABLE IF NOT EXISTS metrics (              -- plain counters per day: tool successes and failures, review notes... never a user name
    day TEXT NOT NULL,
    name TEXT NOT NULL,
    n INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, name)
);
CREATE TABLE IF NOT EXISTS skill_proposals (      -- changes to skills drafted by the curator, waiting for an administrator or manager
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    action TEXT NOT NULL,                       -- edit | add
    description TEXT NOT NULL,
    body TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    flag_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',     -- pending | approved | rejected
    created_at REAL NOT NULL,
    created_by TEXT NOT NULL,
    decided_by TEXT NOT NULL DEFAULT '',
    decided_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS user_skills (            -- a user's own skills: private to them
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    body TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (user_id, name)
);
CREATE TABLE IF NOT EXISTS skill_overrides (     -- approved edits to built-in skills, and skills added by reviewers
    name TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    body TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS subscriptions (       -- the paid plan a user holds; no row (or an expired one) means Free
    user_id TEXT PRIMARY KEY,
    plan TEXT NOT NULL,                         -- pro | master
    period TEXT NOT NULL DEFAULT '',            -- monthly | yearly
    started_at REAL NOT NULL,
    expires_at REAL NOT NULL DEFAULT 0,         -- 0 = no end date (granted by the administrator)
    source TEXT NOT NULL DEFAULT 'admin'        -- admin | razorpay
);
CREATE TABLE IF NOT EXISTS token_usage (         -- Free plan: tokens used today and the end of the cool-down, if one is running
    user_id TEXT PRIMARY KEY,
    day TEXT NOT NULL,
    tokens INTEGER NOT NULL DEFAULT 0,
    blocked_until REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS app_quota (           -- Pro plan: the distinct apps a user built or managed in a calendar month
    user_id TEXT NOT NULL,
    month TEXT NOT NULL,
    app_id TEXT NOT NULL,
    ts REAL NOT NULL,
    PRIMARY KEY (user_id, month, app_id)
);
CREATE TABLE IF NOT EXISTS payments (
    order_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    plan TEXT NOT NULL,
    period TEXT NOT NULL,
    amount INTEGER NOT NULL,                    -- in the smallest currency unit (paise)
    currency TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'created',     -- created | paid
    payment_id TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payments_user ON payments(user_id, created_at);
CREATE TABLE IF NOT EXISTS email_otps (
    user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    salt TEXT NOT NULL,
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    sent_at TEXT NOT NULL DEFAULT '[]'          -- JSON list of send times (for the hourly limit)
);
CREATE TABLE IF NOT EXISTS run_proofs (              -- a project that started in the sandbox: proof for the build gate (readiness.py)
    user_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    at REAL NOT NULL,
    PRIMARY KEY (user_id, digest)
);
CREATE TABLE IF NOT EXISTS notes (                   -- write-ups of conversations, private to the user
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    session_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'agent',            -- agent | user | chat
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_user ON notes(user_id, updated_at);
CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,                         -- 'prompt' | 'blocked_command' | 'build' | 'suspended' | 'hosting'
    detail TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_user ON audit_events(user_id, id);
CREATE TABLE IF NOT EXISTS security_events (       -- refused or suspicious requests: who (address), what, when. Kept 30 days (guard.py)
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    user_id TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_secev_time ON security_events(created_at);
CREATE INDEX IF NOT EXISTS idx_secev_ip ON security_events(ip, id);
CREATE TABLE IF NOT EXISTS blocked_ips (
    ip TEXT PRIMARY KEY,
    reason TEXT NOT NULL DEFAULT '',
    until REAL NOT NULL DEFAULT 0,              -- 0 = until the administrator unblocks it
    auto INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    first_event INTEGER NOT NULL,
    last_event INTEGER NOT NULL,
    risk TEXT NOT NULL,                         -- 'none' | 'low' | 'medium' | 'high'
    status TEXT NOT NULL DEFAULT 'new',         -- 'new' | 'reviewed' | 'dismissed'
    markdown TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_user ON reports(user_id, id);
CREATE TABLE IF NOT EXISTS published_apps (
    app_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    files INTEGER NOT NULL DEFAULT 0,
    has_previous INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    kind TEXT NOT NULL DEFAULT 'web',            -- web = hosted link | kit = managed Android/Windows app with a hosted catalogue (name kept for old databases)
    meta TEXT NOT NULL DEFAULT '{}'              -- kit settings (targets, version label, orientation) as JSON
);
CREATE INDEX IF NOT EXISTS idx_apps_owner ON published_apps(owner_id);
CREATE TABLE IF NOT EXISTS app_secrets (
    app_id TEXT NOT NULL,
    name TEXT NOT NULL,
    blob TEXT NOT NULL,                         -- AES-GCM ciphertext (see vault.py); never plaintext
    updated_at REAL NOT NULL,
    PRIMARY KEY (app_id, name)
);
CREATE TABLE IF NOT EXISTS app_content (
    app_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    item_id TEXT NOT NULL,
    draft TEXT NOT NULL,                        -- what the owner edits in the dashboard (content.py)
    published TEXT NOT NULL DEFAULT '',         -- what customers get; '' = not published yet
    deleted INTEGER NOT NULL DEFAULT 0,         -- deleted in the dashboard, still shown to customers until Publish
    pos INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (app_id, collection, item_id)
);
CREATE TABLE IF NOT EXISTS app_content_seed_ids (
    app_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    sid TEXT NOT NULL,                          -- the normalised title of a starter entry that was loaded once (content.py)
    PRIMARY KEY (app_id, collection, sid)
);
CREATE TABLE IF NOT EXISTS app_content_seeded (
    app_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    PRIMARY KEY (app_id, collection)
);
CREATE TABLE IF NOT EXISTS app_designs (
    app_id TEXT NOT NULL,
    platform TEXT NOT NULL,                     -- android | windows (designs.py)
    draft TEXT NOT NULL DEFAULT '',             -- what the owner edits in the dashboard
    published TEXT NOT NULL DEFAULT '',         -- what customers get (set by Publish)
    seed_hash TEXT NOT NULL DEFAULT '',         -- fingerprint of the project's ui.<platform>.json that seeded it
    seed_pages TEXT NOT NULL DEFAULT '',        -- the page ids of that file: pages added later are merged into an edited design
    edited INTEGER NOT NULL DEFAULT 0,          -- 1 once the owner changed it: a new project file never overwrites it
    PRIMARY KEY (app_id, platform)
);
CREATE TABLE IF NOT EXISTS hosted_apps (
    app_id TEXT PRIMARY KEY,
    desired TEXT NOT NULL DEFAULT 'stopped',    -- running | sleeping (idle, wakes on a visit) | stopped (by the owner)
    data_mode TEXT NOT NULL DEFAULT 'local',    -- local = on this server | provider = the owner's own service
    data_engine TEXT NOT NULL DEFAULT 'sqlite', -- sqlite | postgres | mysql | mongodb | redis | couchdb | libsql | firestore (datastore.py)
    data_provider TEXT NOT NULL DEFAULT '',     -- a preset name such as supabase, only for display
    data_configured INTEGER NOT NULL DEFAULT 0, -- 1 once the owner (or the project's data.json) has chosen
    admin_schema TEXT NOT NULL DEFAULT '', -- the dashboard description from admin.json (admin_kit.py)
    review_mode INTEGER NOT NULL DEFAULT 0, -- 1 = the owner reviews changes and presses Publish; 0 = what the owner saves is live at once
    admin_paths TEXT NOT NULL DEFAULT '["/admin"]', -- paths of the app's own admin pages: served only to the owner's Manage session (admin_session.py)
    image TEXT NOT NULL DEFAULT '',
    host_port INTEGER NOT NULL DEFAULT 0,
    deployed_at REAL NOT NULL DEFAULT 0,
    last_started REAL NOT NULL DEFAULT 0,
    last_used REAL NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS scrape_usage (        -- paid page-scraping requests (Olostep); counted per calendar month
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    day TEXT NOT NULL,
    user_id TEXT NOT NULL,
    host TEXT NOT NULL DEFAULT '',
    credits INTEGER NOT NULL DEFAULT 1,
    ts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scrape_month ON scrape_usage(month);
CREATE TABLE IF NOT EXISTS app_builds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    platforms TEXT NOT NULL,
    package_id TEXT NOT NULL,
    status TEXT NOT NULL,                       -- queued | building | done | failed
    run_url TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    files TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_builds_app ON app_builds(app_id, id);
CREATE TABLE IF NOT EXISTS app_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price REAL,
    image TEXT NOT NULL DEFAULT '',
    in_stock INTEGER NOT NULL DEFAULT 1,
    extra TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_app ON app_items(app_id, collection, id);
CREATE TABLE IF NOT EXISTS app_devices (
    app_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    opens INTEGER NOT NULL DEFAULT 1,
    app_version TEXT NOT NULL DEFAULT '',
    platform TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (app_id, device_id)
);
CREATE TABLE IF NOT EXISTS app_submissions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    app_id TEXT NOT NULL,
    collection TEXT NOT NULL,
    device_id TEXT NOT NULL,
    data TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_subs_app ON app_submissions(app_id, status, id);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_auth_expiry ON auth_sessions(expires_at);

CREATE TABLE IF NOT EXISTS user_photos (      -- a person's profile photo, already cropped and re-encoded by the server (kept apart so user queries never load it)
    user_id TEXT PRIMARY KEY,
    data BLOB NOT NULL,
    content_type TEXT NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS password_resets (  -- one row per reset link e-mailed: only a hash of the token is kept; single use, short life
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_resets_user ON password_resets(user_id, created_at);

CREATE TABLE IF NOT EXISTS permanent_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    fact TEXT NOT NULL COLLATE NOCASE,
    category TEXT NOT NULL DEFAULT 'general',   -- general | preference | profile
    source TEXT NOT NULL DEFAULT 'agent',       -- agent | user
    created_at REAL NOT NULL,
    UNIQUE (user_id, fact)
);
CREATE TABLE IF NOT EXISTS chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ok',          -- ok | error | cancelled (non-ok rows are never sent to the model)
    run_id TEXT,                                -- links an assistant message to its activity trace
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_user_session ON chat_history(user_id, session_id, id);
CREATE TABLE IF NOT EXISTS chat_summaries (
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    upto_id INTEGER NOT NULL,
    summary TEXT NOT NULL,
    PRIMARY KEY (user_id, session_id)
);
CREATE TABLE IF NOT EXISTS transient_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    log_type TEXT NOT NULL,                     -- 'run' = full activity trace of one task
    ref TEXT,                                   -- run id for 'run' rows
    content TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transient_lookup ON transient_logs(user_id, session_id, id);
CREATE INDEX IF NOT EXISTS idx_transient_ref ON transient_logs(ref);
CREATE INDEX IF NOT EXISTS idx_transient_expiry ON transient_logs(expires_at);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        legacy = {r["name"] for r in self._conn.execute("PRAGMA table_info(hosted_apps)")}
        if "owner" in legacy:                       # an unused table from an older version shared this name
            self._conn.execute("DROP TABLE hosted_apps")
        self._conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Databases created before a column existed get it added (CREATE TABLE IF NOT EXISTS does not)."""
        ucols = {r["name"] for r in self._conn.execute("PRAGMA table_info(users)")}
        if "disabled" not in ucols:
            self._conn.execute("ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0")
        for name, ddl in (("full_name", "TEXT NOT NULL DEFAULT ''"), ("phone", "TEXT NOT NULL DEFAULT ''"),
                          ("email", "TEXT NOT NULL DEFAULT ''"), ("email_verified", "INTEGER NOT NULL DEFAULT 0")):
            if name not in ucols:
                self._conn.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
        if "share_flags" not in ucols:
            self._conn.execute("ALTER TABLE users ADD COLUMN share_flags INTEGER NOT NULL DEFAULT 1")
        if "google_sub" not in ucols:
            self._conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT NOT NULL DEFAULT ''")
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_google ON users(google_sub) WHERE google_sub != ''")
        if "manager" not in ucols:
            self._conn.execute("ALTER TABLE users ADD COLUMN manager INTEGER NOT NULL DEFAULT 0")
        icols = {r["name"] for r in self._conn.execute("PRAGMA table_info(app_items)")}
        if "extra" not in icols:
            self._conn.execute("ALTER TABLE app_items ADD COLUMN extra TEXT NOT NULL DEFAULT '{}'")
        hcols = {r["name"] for r in self._conn.execute("PRAGMA table_info(hosted_apps)")}
        for name, ddl in (("deployed_digest", "TEXT NOT NULL DEFAULT ''"), ("data_engine", "TEXT NOT NULL DEFAULT 'sqlite'"), ("data_provider", "TEXT NOT NULL DEFAULT ''"), ("data_configured", "INTEGER NOT NULL DEFAULT 0"), ("admin_paths", "TEXT NOT NULL DEFAULT '[\"/admin\"]'"), ("admin_schema", "TEXT NOT NULL DEFAULT ''"), ("review_mode", "INTEGER NOT NULL DEFAULT 0")):
            if name not in hcols:
                self._conn.execute(f"ALTER TABLE hosted_apps ADD COLUMN {name} {ddl}")
        dcols = {r["name"] for r in self._conn.execute("PRAGMA table_info(app_designs)")}
        if "seed_pages" not in dcols:
            self._conn.execute("ALTER TABLE app_designs ADD COLUMN seed_pages TEXT NOT NULL DEFAULT ''")
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(published_apps)")}
        for name, ddl in (("kind", "TEXT NOT NULL DEFAULT 'web'"), ("meta", "TEXT NOT NULL DEFAULT '{}'")):
            if name not in cols:
                self._conn.execute(f"ALTER TABLE published_apps ADD COLUMN {name} {ddl}")

    def _run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        with self._lock:
            return fn(self._conn)

    async def snapshot(self, dest: str) -> int:
        """A consistent copy of the whole database into `dest` (SQLite's online backup: safe while the server is running). Returns its size."""
        def op(conn: sqlite3.Connection) -> int:
            out = sqlite3.connect(dest)
            try:
                conn.backup(out)
            finally:
                out.close()
            os.chmod(dest, 0o600)
            return os.path.getsize(dest)
        return await asyncio.to_thread(self._run, op)

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run a write statement; returns rowcount."""
        def op(c: sqlite3.Connection) -> int:
            return c.execute(sql, params).rowcount
        return await asyncio.to_thread(self._run, op)

    async def insert(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run an INSERT; returns the new row id."""
        def op(c: sqlite3.Connection) -> int:
            return c.execute(sql, params).lastrowid
        return await asyncio.to_thread(self._run, op)

    async def fetchall(self, sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
        def op(c: sqlite3.Connection) -> List[sqlite3.Row]:
            return c.execute(sql, params).fetchall()
        return await asyncio.to_thread(self._run, op)

    async def fetchone(self, sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        def op(c: sqlite3.Connection) -> Optional[sqlite3.Row]:
            return c.execute(sql, params).fetchone()
        return await asyncio.to_thread(self._run, op)

    async def transaction(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        """Run `fn(conn)` atomically."""
        def op(c: sqlite3.Connection) -> Any:
            c.execute("BEGIN IMMEDIATE")
            try:
                result = fn(c)
                c.execute("COMMIT")
                return result
            except Exception:
                c.execute("ROLLBACK")
                raise
        return await asyncio.to_thread(self._run, op)

    def close(self) -> None:
        with self._lock:
            self._conn.close()
