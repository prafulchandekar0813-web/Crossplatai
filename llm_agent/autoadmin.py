"""The automatic admin: lists, add, edit and delete for whatever an app keeps in SQLite files or JSON list files.

The assistant does not have to write an /admin-api for this. The platform reads the app's own data folder (DATA_DIR), finds the tables and
files, and draws them in the same dashboard as every other admin. This file uses the standard library only: the platform ships it next to the app
(as wb_autoadmin.py) and runs it where the app's data is (inside the app's container, or on disk), so it also works for apps hosted in Docker.

    python wb_autoadmin.py <data_dir>      reads one JSON operation from stdin, prints one JSON answer

Operations: {"action": "schema"} | {"action": "list", "name"} | {"action": "create", "name", "data"} |
            {"action": "update", "name", "id", "data"} | {"action": "delete", "name", "id"}.
Columns that hold passwords, hashes, tokens or secrets are never shown or changed. SQL values are always parameters; table and column
names are checked against the real schema before they are used.
"""
import base64
import json
import os
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Tuple

DB_EXT = (".db", ".sqlite", ".sqlite3")
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MAX_ROWS, MAX_FILE, MAX_OPTIONS, MAX_TABLES = 500, 5 * 1024 * 1024, 300, 20
USERS_TABLE = re.compile(r"^(users?|members?|customers?|accounts?|profiles?|subscribers?|app_users?|clients?)$", re.I)
USERS_NEED = ("email", "username", "user_name", "phone", "mobile", "login")
CHOICES = {"role": ["user", "staff", "admin"], "plan": ["free", "premium"], "tier": ["free", "premium"], "status": ["active", "blocked"], "type": []}
SKIP_TABLES = re.compile(r"^(sqlite_|alembic_|django_|auth_|migrations?$|schema_migrations$|_)", re.I)
SUGGEST = re.compile(r"(^|_)(status|state|type|kind|category|priority|stage|channel|method|source|gender|size|unit|currency)$", re.I)

# A column is protected when its NAME says it holds a secret. Words are matched whole ("hashtag" and "sessions" are not secrets).
HIDDEN_WORDS = {"password", "passwd", "pwd", "passcode", "hash", "hashed", "token", "secret", "salt", "otp", "totp", "csrf", "credential", "cvv", "cvc"}
HIDDEN_NAMES = {"pass", "passw", "apikey", "accesskey", "privatekey", "secretkey", "cardnumber", "cardno", "cardnum", "sessionid", "sessiontoken", "sessionkey"}
HIDDEN_PAIRS = {(a, b) for a in ("api", "access", "private", "secret", "signing", "encryption", "master") for b in ("key",)} | \
    {("card", "number"), ("card", "no"), ("card", "num"), ("card", "pan"), ("session", "id"), ("session", "token"), ("session", "key"), ("session", "cookie")}


def _tokens(name: str) -> List[str]:
    return [t for t in re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name)).lower()) if t]


def is_hidden(name: str) -> bool:
    toks = _tokens(name)
    if "".join(toks) in HIDDEN_NAMES:
        return True
    one = [t[:-1] if t.endswith("s") and len(t) > 3 else t for t in toks]          # tokens -> token, credentials -> credential
    if any(t in HIDDEN_WORDS or t.startswith(("password", "passwd")) or (t.endswith("hash") and len(t) > 4) for t in one):
        return True
    return any((one[i], one[i + 1]) in HIDDEN_PAIRS for i in range(len(one) - 1))


class AutoAdminError(ValueError):
    pass


def _label(key: str) -> str:
    return re.sub(r"[_-]+", " ", key).strip().capitalize() or key


def _field_type(col: str, decl: str) -> str:
    c, d = col.lower(), (decl or "").upper()
    if re.search(r"(^|_)(is|has|can)_|^(active|enabled|available|visible|published|done|paid|featured|verified|blocked|banned|suspended|disabled)$", c) or "BOOL" in d:
        return "toggle"
    if re.search(r"(^|_)(until|expires?|expiry|valid_to|valid_until|ends?|renews?)(_at|_on)?$", c):
        return "date"
    if re.search(r"image|photo|picture|thumbnail|avatar|logo|banner", c):
        return "image"
    if re.search(r"video", c):
        return "video"
    if re.search(r"(^|_)(url|link|website)$", c):
        return "url"
    if re.search(r"colou?r", c):
        return "color"
    if re.search(r"(^|_)(date|day)$|_(at|on)$|^(created|updated|date)", c):
        return "date" if re.search(r"(^|_)(date|day)$|^date", c) else "text"
    if any(t in d for t in ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")):
        return "price" if re.search(r"price|amount|cost|total|fee|salary", c) else "number"
    if re.search(r"desc|body|notes?|content|message|details|bio|about|text$", c):
        return "longtext"
    return "text"


def _dbs(data_dir: str) -> List[str]:
    found: List[str] = []
    base = os.path.abspath(data_dir)
    for root, dirs, files in os.walk(base):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "node_modules", "backups", "uploads")]
        if root[len(base):].count(os.sep) > 2:
            dirs[:] = []
        for f in files:
            if f.lower().endswith(DB_EXT) and not f.endswith(("-wal", "-shm", "-journal")):
                p = os.path.join(root, f)
                try:
                    with open(p, "rb") as fh:
                        if fh.read(16) == b"SQLite format 3\x00":
                            found.append(p)
                except OSError:
                    pass
    return sorted(found)


def _jsons(data_dir: str) -> List[str]:
    out: List[str] = []
    try:
        names = sorted(os.listdir(data_dir))
    except OSError:
        return out
    for f in names:
        p = os.path.join(data_dir, f)
        if f.lower().endswith(".json") and os.path.isfile(p) and 2 < os.path.getsize(p) <= MAX_FILE and not f.startswith(("_", ".")):
            rows = _read_json(p)
            if rows is not None and rows and all(isinstance(r, dict) for r in rows):
                out.append(p)
    return out


def _read_json(path: str) -> Optional[List[Any]]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if isinstance(data, dict):                                   # {"items": [...]} or {"products": [...]}
        lists = [v for v in data.values() if isinstance(v, list)]
        return lists[0] if len(lists) == 1 and len(data) <= 3 else None
    return data if isinstance(data, list) else None


def _connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path, timeout=5)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")            # the app's own rules (cascades, "still in use") must hold here too
    return con


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def _scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def _scan(data_dir: str) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """(name -> {kind: sqlite|json, path, table, key, columns, fks, sql, label}, notes about what could not be shown)"""
    out: Dict[str, Dict[str, Any]] = {}
    notes: List[str] = []

    def add(base: str, entry: Dict[str, Any]) -> None:
        name = re.sub(r"[^a-z0-9_-]+", "_", base.lower()).strip("_-")[:40] or "data"
        if not NAME.fullmatch(name):
            name = "t" + name
        n, i = name, 2
        while n in out:
            n, i = f"{name[:36]}_{i}", i + 1
        out[n] = entry

    for p in _dbs(data_dir):
        try:
            con = _connect(p)
        except sqlite3.Error:
            continue
        try:
            for t in con.execute("SELECT name, sql FROM sqlite_master WHERE type='table'").fetchall():
                table = t["name"]
                if SKIP_TABLES.match(table):
                    continue
                cols = con.execute(f"PRAGMA table_info({_q(table)})").fetchall()
                if not cols:
                    continue
                key = ""
                try:
                    con.execute(f"SELECT rowid FROM {_q(table)} LIMIT 1")
                except sqlite3.Error:                                       # WITHOUT ROWID: addressed by its one primary key column
                    pks = [c["name"] for c in cols if c["pk"]]
                    if len(pks) != 1:
                        notes.append(f"“{_label(table)}” is not shown: its rows are identified by several columns together, which this admin cannot address safely.")
                        continue
                    key = pks[0]
                fks = {}
                for f in con.execute(f"PRAGMA foreign_key_list({_q(table)})").fetchall():
                    if f["to"] and sum(1 for g in con.execute(f"PRAGMA foreign_key_list({_q(table)})").fetchall() if g["id"] == f["id"]) == 1:
                        fks[f["from"]] = {"table": f["table"], "to": f["to"], "on_delete": (f["on_delete"] or "NO ACTION").upper()}
                    elif not f["to"]:
                        target = [c["name"] for c in con.execute(f"PRAGMA table_info({_q(f['table'])})").fetchall() if c["pk"]]
                        if len(target) == 1:
                            fks[f["from"]] = {"table": f["table"], "to": target[0], "on_delete": (f["on_delete"] or "NO ACTION").upper()}
                add(table, {"kind": "sqlite", "path": p, "table": table, "key": key, "label": _label(table), "fks": fks, "sql": t["sql"] or "",
                            "columns": [{"name": c["name"], "decl": c["type"] or "", "notnull": bool(c["notnull"]), "pk": bool(c["pk"]), "default": c["dflt_value"]} for c in cols]})
        except sqlite3.Error:
            pass
        finally:
            con.close()
    for p in _jsons(data_dir):
        rows = _read_json(p) or []
        sample: Dict[str, List[Any]] = {}
        for r in rows[:50]:
            for k, v in r.items():
                if isinstance(k, str):
                    sample.setdefault(k, []).append(v)
        columns = []
        for k, vals in list(sample.items())[:40]:
            if not all(_scalar(v) for v in vals):
                continue                                                    # a nested list or object is kept as it is, never flattened into text
            kinds = {type(v) for v in vals if v is not None}
            decl = "BOOL" if kinds == {bool} else "REAL" if kinds and kinds <= {int, float} and float in kinds else "INTEGER" if kinds == {int} else ""
            columns.append({"name": k, "decl": decl, "notnull": False, "pk": k == "id", "default": None})
        name = os.path.splitext(os.path.basename(p))[0]
        add(name, {"kind": "json", "path": p, "table": "", "key": "", "label": _label(name), "fks": {}, "sql": "", "columns": columns})
    return out, notes


def catalog(data_dir: str) -> Dict[str, Dict[str, Any]]:
    return _scan(data_dir)[0]


def _editable(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    cols = []
    for c in entry["columns"]:
        if is_hidden(c["name"]) or "BLOB" in c["decl"].upper():
            continue                                               # secrets, and pictures or files stored inside the database, are never shown or rewritten
        if entry["kind"] == "sqlite" and c["pk"] and not entry["key"] and "INT" in c["decl"].upper():
            continue                                               # the automatic row number is not something the owner types
        if entry["kind"] == "json" and c["name"] == "id":
            continue
        cols.append(c)
    return cols


def _blocked_columns(entry: Dict[str, Any]) -> List[str]:
    """Protected columns a new row cannot do without (no default): a row added here would be refused by the database."""
    return [c["name"] for c in entry["columns"] if entry["kind"] == "sqlite" and is_hidden(c["name"]) and c["notnull"] and c["default"] is None and not c["pk"]]


def is_users(entry: Dict[str, Any]) -> bool:
    """A table of the app's own people (users, members, customers...): shown first, as Users, with dropdowns for role, plan and status."""
    names = {c["name"].lower() for c in entry["columns"]}
    if entry["kind"] != "sqlite" or not any(n in names for n in USERS_NEED):
        return False
    # the usual names, or any table that holds sign-in credentials with an identity (students, patients, players, tutors who log in...)
    return bool(USERS_TABLE.match(entry["table"])) or any(re.search(r"password|passwd|pwd_?hash", n) for n in names)


def _distinct(entry: Dict[str, Any], col: str, limit: int = 12) -> List[str]:
    try:
        con = _connect(entry["path"])
        try:
            rows = con.execute(f"SELECT DISTINCT {_q(col)} FROM {_q(entry['table'])} WHERE {_q(col)} IS NOT NULL AND {_q(col)} != '' LIMIT {int(limit)}").fetchall()
        finally:
            con.close()
        return [str(r[0])[:40] for r in rows]
    except sqlite3.Error:
        return []


def _select_options(entry: Dict[str, Any], col: str) -> List[str]:
    base = CHOICES.get(col.lower())
    if base is None:
        return []
    out = list(base)
    for v in _distinct(entry, col):
        if v not in out:
            out.append(v)
    return out[:20]


def _check_options(entry: Dict[str, Any], col: str) -> List[str]:
    """CHECK (status IN ('a','b')) in the table definition: the only values the database accepts."""
    m = re.search(r"CHECK\s*\(\s*[\"`\[]?" + re.escape(col) + r"[\"`\]]?\s+IN\s*\(([^)]*)\)", entry.get("sql", ""), re.I)
    return re.findall(r"'([^']*)'", m.group(1)) if m else []


def _title_col(entry: Dict[str, Any]) -> Optional[str]:
    cols = [c for c in _editable(entry) if not c["pk"] or entry["key"]]
    for c in cols:
        if _field_type(c["name"], c["decl"]) == "text" and re.search(r"name|title|label|subject|email|code|sku|slug", c["name"], re.I):
            return c["name"]
    for c in cols:
        if _field_type(c["name"], c["decl"]) in ("text", "longtext") and c["name"] not in entry["fks"]:
            return c["name"]
    return cols[0]["name"] if cols else None


def _fk_options(entry: Dict[str, Any], cat: Dict[str, Dict[str, Any]], col: str) -> Optional[List[Dict[str, str]]]:
    """The rows a link column can point at, as {value, label}: so the owner picks "Gel manicure", not a number."""
    fk = entry["fks"].get(col)
    ref = next((e for e in cat.values() if e["kind"] == "sqlite" and e["path"] == entry["path"] and e["table"] == fk["table"]), None) if fk else None
    if not ref:
        return None
    label = _title_col(ref) or fk["to"]
    try:
        con = _connect(entry["path"])
        try:
            rows = con.execute(f"SELECT {_q(fk['to'])} AS v, {_q(label)} AS l FROM {_q(ref['table'])} ORDER BY l COLLATE NOCASE LIMIT {MAX_OPTIONS + 1}").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    if len(rows) > MAX_OPTIONS:
        return None                                                  # too many to pick from a list: it stays a plain box
    return [{"value": str(r["v"]), "label": (str(r["l"]) if r["l"] not in (None, "") else str(r["v"]))[:60]} for r in rows]


def _plain_dates(entry: Dict[str, Any], col: str) -> bool:
    vals = _distinct(entry, col, 30) if entry["kind"] == "sqlite" else []
    return all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) for v in vals)


def schema(data_dir: str) -> Dict[str, Any]:
    cat, notes = _scan(data_dir)
    collections = []
    for name, e in list(cat.items())[:MAX_TABLES]:
        people = is_users(e)
        fields = []
        for c in _editable(e)[:40]:
            ftype = _field_type(c["name"], c["decl"])
            if ftype == "date" and not _plain_dates(e, c["name"]):
                ftype = "text"                                       # a date box would blank a value like 2026-12-21T10:30
            f: Dict[str, Any] = {"key": c["name"], "label": _label(c["name"]), "type": ftype}
            if c["name"] in e["fks"]:
                f["label"] = re.sub(r"\s+(id|key|code|no)$", "", f["label"], flags=re.I) or f["label"]       # "Customer id" -> "Customer"
            if (c["notnull"] and c["default"] is None and e["kind"] == "sqlite") or (e["key"] and c["name"] == e["key"]):
                f["required"] = True
            if people and f["type"] in ("text", "longtext") and (opts := _select_options(e, c["name"])):
                f["type"], f["options"] = "select", opts
            elif e["kind"] == "sqlite" and c["name"] in e["fks"] and (opts := _fk_options(e, cat, c["name"])) is not None:
                f["type"], f["options"] = "select", opts
            elif e["kind"] == "sqlite" and (opts := _check_options(e, c["name"])):
                f["type"], f["options"] = "select", opts
            elif e["kind"] == "sqlite" and not people and f["type"] == "text" and SUGGEST.search(c["name"]) and 0 < len(opts := _distinct(e, c["name"], 13)) <= 12:
                f["options"] = opts                                  # a text box that suggests the values already in use
            if e["key"] and c["name"] == e["key"]:
                f["help"] = "This is the entry's key. It must be different for every entry."
            fields.append(f)
        if not fields:
            continue
        title = _title_col(e)
        if not any(f["key"] == title and f["type"] == "text" and re.search(r"name|title|label|subject|email|code|sku|slug", title or "", re.I) for f in fields):
            title = next((f["key"] for f in fields if f["type"] == "select" and isinstance(f.get("options", [None])[0], dict)), title)
        collections.append({"name": name, "label": "Users" if people else e["label"], "title": title or fields[0]["key"], "fields": fields, "store": "auto", **({"kind": "users"} if people else {})})
    collections.sort(key=lambda c: c.get("kind") != "users")                 # the people come first
    if len(cat) > MAX_TABLES:
        notes.append(f"Only the first {MAX_TABLES} of {len(cat)} tables are shown.")
    return {"title": "", "collections": collections, "notes": notes}


def _coerce(col: Dict[str, Any], value: Any, ftype: str, kind: str = "sqlite") -> Any:
    decl = col["decl"].upper()
    if value is None or value == "":
        return None
    if ftype == "toggle":
        on = value in (True, 1, "1", "true", "True", "yes", "on")
        return on if kind == "json" else (1 if on else 0)
    if ftype in ("number", "price") or (ftype == "select" and "INT" in decl) or (kind == "json" and decl in ("INTEGER", "REAL")):
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise AutoAdminError(f"{_label(col['name'])} must be a number.")
        return int(n) if n == int(n) and "REAL" not in decl and "FLOA" not in decl and "DOUB" not in decl and "NUM" not in decl and "DEC" not in decl else n
    return str(value)[:20000]


def _row_out(entry: Dict[str, Any], row: Any, rid: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {"id": str(rid)}
    for c in _editable(entry):
        v = row[c["name"]] if entry["kind"] == "sqlite" else row.get(c["name"])
        if isinstance(v, (bytes, bytearray)):
            v = ""
        if _field_type(c["name"], c["decl"]) == "toggle":
            v = bool(v)
        item[c["name"]] = v
    return item


def _clean(entry: Dict[str, Any], data: Dict[str, Any], partial: bool) -> Dict[str, Any]:
    """The values to write. On a new entry a blank box is left out, so the database's own default applies; on an edit, a blank clears the value."""
    if not isinstance(data, dict):
        raise AutoAdminError("That is not valid data.")
    out: Dict[str, Any] = {}
    for c in _editable(entry):
        blank = c["name"] not in data or data[c["name"]] is None or data[c["name"]] == ""
        required = entry["kind"] == "sqlite" and ((c["notnull"] and c["default"] is None) or (bool(entry["key"]) and c["name"] == entry["key"]))
        if blank:
            if partial and c["name"] in data and required:
                raise AutoAdminError(f"{_label(c['name'])} is required.")
            if partial and c["name"] in data:
                out[c["name"]] = None
            elif not partial and required and not (c["pk"] and not entry["key"]):
                raise AutoAdminError(f"{_label(c['name'])} is required.")
            continue
        out[c["name"]] = _coerce(c, data[c["name"]], _field_type(c["name"], c["decl"]), entry["kind"])
    return out


def _json_write(path: str, rows: List[Any]) -> None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            original = json.load(fh)
    except (OSError, ValueError):
        original = None
    payload: Any = rows
    if isinstance(original, dict):
        key = next((k for k, v in original.items() if isinstance(v, list)), "items")
        payload = {**original, key: rows}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def handle(data_dir: str, op: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    """(http status, json answer). Never raises for bad input."""
    try:
        action = op.get("action")
        if action == "schema":
            return 200, schema(data_dir)
        cat = catalog(data_dir)
        entry = cat.get(str(op.get("name", "")))
        if not entry or not _editable(entry):
            return 404, {"error": "Unknown list."}
        if entry["kind"] == "sqlite":
            return _sqlite_op(entry, action, op)
        return _json_op(entry, action, op)
    except AutoAdminError as e:
        return 400, {"error": str(e)}
    except sqlite3.OperationalError as e:
        return 409, {"error": "The database could not be changed right now: " + str(e)[:160]}
    except (OSError, ValueError) as e:
        return 500, {"error": "The data could not be read or saved: " + str(e)[:160]}


def _enc(v: Any) -> str:
    return "k_" + base64.urlsafe_b64encode(str(v).encode()).decode().rstrip("=")


def _dec(s: str) -> Optional[str]:
    if not s.startswith("k_"):
        return None
    try:
        return base64.urlsafe_b64decode(s[2:] + "=" * (-len(s[2:]) % 4)).decode()
    except (ValueError, UnicodeDecodeError):
        return None


def _used_by(con: sqlite3.Connection, entry: Dict[str, Any], where: str, param: Any) -> str:
    """"16 bookings, 3 reviews": the rows that still point at the entry, so the owner knows why it cannot be deleted."""
    parts = []
    for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        for f in con.execute(f"PRAGMA foreign_key_list({_q(t['name'])})").fetchall():
            if f["table"] != entry["table"]:
                continue
            to = f["to"] or next((c["name"] for c in entry["columns"] if c["pk"]), "rowid")
            mine = con.execute(f"SELECT {_q(to)} FROM {_q(entry['table'])} WHERE {where}", (param,)).fetchone()
            if mine is None or (f["on_delete"] or "").upper() == "CASCADE":
                continue
            n = con.execute(f"SELECT COUNT(*) FROM {_q(t['name'])} WHERE {_q(f['from'])}=?", (mine[0],)).fetchone()[0]
            if n:
                parts.append(f"{n} {_label(t['name']).lower()}")
    return ", ".join(parts)


def _friendly(e: sqlite3.IntegrityError, entry: Dict[str, Any], action: str, used: str = "") -> str:
    msg = str(e)
    col = lambda m: _label(m.group(1).split(".")[-1])
    if m := re.search(r"NOT NULL constraint failed: ([\w.]+)", msg):
        return f"{col(m)} is required."
    if m := re.search(r"UNIQUE constraint failed: ([\w.]+)", msg):
        return f"{col(m)} is already used by another entry. It must be different for every entry."
    if m := re.search(r"CHECK constraint failed: (.+)", msg):
        return f"That value is not allowed here (the app only accepts: {m.group(1)[:100]})."
    if "FOREIGN KEY" in msg:
        if action == "delete":
            return f"It cannot be deleted because it is still used by {used}. Delete or change those first." if used else "It cannot be deleted because other entries still use it."
        return "One of the linked entries you chose does not exist (any more). Pick it from the list."
    return "The database refused that entry: " + msg[:160]


def _search(entry: Dict[str, Any], q: str, cat_cols: List[Dict[str, Any]]) -> Tuple[str, List[Any]]:
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    clauses, params = [], []
    for c in cat_cols:
        clauses.append(f"CAST({_q(c['name'])} AS TEXT) LIKE ? ESCAPE '\\'")
        params.append(like)
        fk = entry["fks"].get(c["name"])
        if fk:                                                        # also find a booking by the service or customer NAME it points at
            clauses.append(f"{_q(c['name'])} IN (SELECT {_q(fk['to'])} FROM {_q(fk['table'])} WHERE " + " OR ".join(
                f"CAST({_q(x['name'])} AS TEXT) LIKE ? ESCAPE '\\'" for x in _fk_text_cols(entry, fk)) + ")" if _fk_text_cols(entry, fk) else "0")
            params.extend([like] * len(_fk_text_cols(entry, fk)))
    return ("(" + " OR ".join(clauses) + ")", params) if clauses else ("1", [])


def _fk_text_cols(entry: Dict[str, Any], fk: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        con = _connect(entry["path"])
        try:
            cols = con.execute(f"PRAGMA table_info({_q(fk['table'])})").fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return []
    return [{"name": c["name"]} for c in cols if not c["pk"] and not is_hidden(c["name"]) and "BLOB" not in (c["type"] or "").upper() and _field_type(c["name"], c["type"] or "") in ("text", "longtext")][:4]


def _page(op: Dict[str, Any]) -> Tuple[str, int]:
    try:
        offset = max(0, int(op.get("offset") or 0))
    except (TypeError, ValueError):
        offset = 0
    return str(op.get("q") or "").strip()[:100], offset


def _sqlite_op(entry: Dict[str, Any], action: Any, op: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    t = _q(entry["table"])
    key = _q(entry["key"]) if entry["key"] else "rowid"
    names = [c["name"] for c in _editable(entry)]
    sel = ", ".join([f"{key} AS __id"] + [_q(n) for n in names])
    gone = (404, {"error": "That entry no longer exists. Reload the page."})
    enc = (lambda v: _enc(v)) if entry["key"] else (lambda v: str(v))

    def addr(rid: Any) -> Optional[Any]:
        if entry["key"]:
            return _dec(str(rid))
        return int(rid) if str(rid).isdigit() else None

    con = _connect(entry["path"])
    try:
        if action == "list":
            q, offset = _page(op)
            where, params = _search(entry, q, _editable(entry)) if q else ("1", [])
            total = con.execute(f"SELECT COUNT(*) FROM {t} WHERE {where}", params).fetchone()[0]
            rows = con.execute(f"SELECT {sel} FROM {t} WHERE {where} ORDER BY {key} DESC LIMIT {MAX_ROWS} OFFSET {offset}", params).fetchall()
            return 200, {"items": [_row_out(entry, r, enc(r["__id"])) for r in rows], "total": total, "offset": offset}
        if action == "create":
            missing = _blocked_columns(entry)
            if missing:
                who = "People" if is_users(entry) else "Entries"
                return 400, {"error": f"{who} cannot be added here: this table needs {', '.join(_label(m).lower() for m in missing)}, which the admin keeps protected and never sets. Add new ones from the app itself."}
            data = _clean(entry, op.get("data") or {}, False)
            if data:
                cur = con.execute(f"INSERT INTO {t} ({', '.join(_q(k) for k in data)}) VALUES ({', '.join('?' for _ in data)})", list(data.values()))
            else:
                cur = con.execute(f"INSERT INTO {t} DEFAULT VALUES")
            con.commit()
            new_id = data.get(entry["key"]) if entry["key"] else cur.lastrowid
            row = con.execute(f"SELECT {sel} FROM {t} WHERE {key}=?", (new_id,)).fetchone()
            return 201, _row_out(entry, row, enc(new_id))
        if action not in ("update", "delete"):
            return 405, {"error": "That action is not available here."}
        rid = addr(op.get("id", ""))
        if rid is None:
            return gone
        if action == "update":
            data = _clean(entry, op.get("data") or {}, True)
            current = con.execute(f"SELECT {', '.join(_q(n) for n in names)} FROM {t} WHERE {key}=?", (rid,)).fetchone() if names else None
            if names and current is None:
                return gone
            changes = {}
            for k, v in data.items():                                  # only what really changed is written: nothing else in the row is touched
                cur_v = current[k]
                if isinstance(cur_v, (bytes, bytearray)) or cur_v == v or (cur_v is not None and v is not None and str(cur_v) == str(v)):
                    continue
                changes[k] = v
            if changes:
                cur = con.execute(f"UPDATE {t} SET {', '.join(_q(k) + '=?' for k in changes)} WHERE {key}=?", [*changes.values(), rid])
                con.commit()
                if cur.rowcount == 0:
                    return gone
            new_key = changes.get(entry["key"], rid) if entry["key"] else rid
            row = con.execute(f"SELECT {sel} FROM {t} WHERE {key}=?", (new_key,)).fetchone()
            if row is None:
                return gone
            return 200, _row_out(entry, row, enc(new_key))
        try:
            cur = con.execute(f"DELETE FROM {t} WHERE {key}=?", (rid,))
            con.commit()
        except sqlite3.IntegrityError as e:
            con.rollback()
            return 400, {"error": _friendly(e, entry, "delete", _used_by(con, entry, f"{key}=?", rid))}
        return (200, {"ok": True}) if cur.rowcount else gone
    except sqlite3.IntegrityError as e:
        con.rollback()
        return 400, {"error": _friendly(e, entry, str(action))}
    finally:
        con.close()


def _json_op(entry: Dict[str, Any], action: Any, op: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    rows = _read_json(entry["path"])
    if rows is None:
        return 404, {"error": "That file is not a list any more."}
    if action == "list":
        q, offset = _page(op)
        indexed = [(i, r) for i, r in enumerate(rows)]
        if q:
            indexed = [(i, r) for i, r in indexed if q.lower() in json.dumps(r, ensure_ascii=False, default=str).lower()]
        page = list(reversed(indexed))[offset:offset + MAX_ROWS]
        return 200, {"items": [_row_out(entry, r, i) for i, r in page], "total": len(indexed), "offset": offset}
    if action == "create":
        data = _clean(entry, op.get("data") or {}, False)
        ids = [r.get("id") for r in rows if isinstance(r.get("id"), int)]
        if any("id" == c["name"] for c in entry["columns"]):
            data["id"] = (max(ids) + 1) if ids else 1
        rows.append(data)
        _json_write(entry["path"], rows)
        return 201, _row_out(entry, data, len(rows) - 1)
    rid = str(op.get("id", ""))
    if not rid.isdigit() or int(rid) >= len(rows):
        return 404, {"error": "That entry no longer exists. Reload the page."}
    i = int(rid)
    if action == "update":
        rows[i] = {**rows[i], **_clean(entry, op.get("data") or {}, True)}
        _json_write(entry["path"], rows)
        return 200, _row_out(entry, rows[i], i)
    if action == "delete":
        rows.pop(i)
        _json_write(entry["path"], rows)
        return 200, {"ok": True}
    return 405, {"error": "That action is not available here."}


def main(argv: List[str]) -> int:
    data_dir = argv[1] if len(argv) > 1 else os.environ.get("DATA_DIR", ".")
    try:
        op = json.loads(sys.stdin.read(1_100_000) or "{}")
    except ValueError:
        print(json.dumps({"status": 400, "body": {"error": "That is not valid data."}}))
        return 0
    status, body = handle(data_dir, op if isinstance(op, dict) else {})
    print(json.dumps({"status": status, "body": body}, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
