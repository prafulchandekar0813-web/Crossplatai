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
import json
import os
import re
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Tuple

DB_EXT = (".db", ".sqlite", ".sqlite3")
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MAX_ROWS, MAX_FILE = 500, 5 * 1024 * 1024
HIDDEN = re.compile(r"pass(word|wd)?|hash|token|secret|salt|api_?key|session|csrf|otp|credential|card_?(no|num)|cvv", re.I)
USERS_TABLE = re.compile(r"^(users?|members?|customers?|accounts?|profiles?|subscribers?|app_users?|clients?)$", re.I)
USERS_NEED = ("email", "username", "user_name", "phone", "mobile", "login")
CHOICES = {"role": ["user", "staff", "admin"], "plan": ["free", "premium"], "tier": ["free", "premium"], "status": ["active", "blocked"], "type": []}
SKIP_TABLES = re.compile(r"^(sqlite_|alembic_|django_|auth_|migrations?$|schema_migrations$|_)", re.I)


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
    return con


def _q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def catalog(data_dir: str) -> Dict[str, Dict[str, Any]]:
    """name -> {kind: sqlite|json, path, table, columns:[{name, type, notnull, pk, decl}], label}"""
    out: Dict[str, Dict[str, Any]] = {}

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
            for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                table = t["name"]
                if SKIP_TABLES.match(table):
                    continue
                cols = con.execute(f"PRAGMA table_info({_q(table)})").fetchall()
                if not cols:
                    continue
                try:
                    con.execute(f"SELECT rowid FROM {_q(table)} LIMIT 1")
                except sqlite3.Error:
                    continue                                       # WITHOUT ROWID tables cannot be addressed safely: left out
                add(table, {"kind": "sqlite", "path": p, "table": table, "label": _label(table),
                            "columns": [{"name": c["name"], "decl": c["type"] or "", "notnull": bool(c["notnull"]), "pk": bool(c["pk"]), "default": c["dflt_value"]} for c in cols]})
        except sqlite3.Error:
            pass
        finally:
            con.close()
    for p in _jsons(data_dir):
        rows = _read_json(p) or []
        keys: List[str] = []
        for r in rows[:50]:
            for k in r:
                if k not in keys and isinstance(k, str):
                    keys.append(k)
        add(os.path.splitext(os.path.basename(p))[0], {"kind": "json", "path": p, "table": "", "label": _label(os.path.splitext(os.path.basename(p))[0]),
                                                      "columns": [{"name": k, "decl": "", "notnull": False, "pk": k == "id", "default": None} for k in keys[:40]]})
    return out


def _editable(entry: Dict[str, Any]) -> List[Dict[str, Any]]:
    cols = []
    for c in entry["columns"]:
        if HIDDEN.search(c["name"]):
            continue
        if entry["kind"] == "sqlite" and c["pk"] and "INT" in c["decl"].upper():
            continue                                               # the automatic row number is not something the owner types
        if entry["kind"] == "json" and c["name"] == "id":
            continue
        cols.append(c)
    return cols


def is_users(entry: Dict[str, Any]) -> bool:
    """A table of the app's own people (users, members, customers...): shown first, as Users, with dropdowns for role, plan and status."""
    names = {c["name"].lower() for c in entry["columns"]}
    return entry["kind"] == "sqlite" and bool(USERS_TABLE.match(entry["table"])) and any(n in names for n in USERS_NEED)


def _distinct(entry: Dict[str, Any], col: str) -> List[str]:
    try:
        con = _connect(entry["path"])
        try:
            rows = con.execute(f"SELECT DISTINCT {_q(col)} FROM {_q(entry['table'])} WHERE {_q(col)} IS NOT NULL AND {_q(col)} != '' LIMIT 12").fetchall()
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


def schema(data_dir: str) -> Dict[str, Any]:
    cat = catalog(data_dir)
    collections = []
    for name, e in list(cat.items())[:20]:
        people = is_users(e)
        fields = []
        for c in _editable(e)[:40]:
            f = {"key": c["name"], "label": _label(c["name"]), "type": _field_type(c["name"], c["decl"]), **({"required": True} if c["notnull"] and c["default"] is None and e["kind"] == "sqlite" else {})}
            if people and f["type"] in ("text", "longtext") and (opts := _select_options(e, c["name"])):
                f["type"], f["options"] = "select", opts
            fields.append(f)
        if not fields:
            continue
        title = next((f["key"] for f in fields if f["type"] in ("text",) and re.search(r"name|title|label|subject|email", f["key"], re.I)), fields[0]["key"])
        collections.append({"name": name, "label": "Users" if people else e["label"], "title": title, "fields": fields, "store": "auto", **({"kind": "users"} if people else {})})
    collections.sort(key=lambda c: c.get("kind") != "users")                 # the people come first
    return {"title": "", "collections": collections}


def _coerce(col: Dict[str, Any], value: Any, ftype: str) -> Any:
    if value is None or value == "":
        return None if not col["notnull"] or col["default"] is not None else ("" if "INT" not in col["decl"].upper() and not any(t in col["decl"].upper() for t in ("REAL", "FLOA", "NUM", "DEC", "DOUB")) else 0)
    if ftype == "toggle":
        return 1 if value in (True, 1, "1", "true", "True", "yes", "on") else 0
    if ftype in ("number", "price"):
        try:
            n = float(value)
        except (TypeError, ValueError):
            raise AutoAdminError(f"{_label(col['name'])} must be a number.")
        return int(n) if n == int(n) and "REAL" not in col["decl"].upper() and "FLOA" not in col["decl"].upper() and ftype == "number" else n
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
    if not isinstance(data, dict):
        raise AutoAdminError("That is not valid data.")
    out: Dict[str, Any] = {}
    for c in _editable(entry):
        if c["name"] in data:
            out[c["name"]] = _coerce(c, data[c["name"]], _field_type(c["name"], c["decl"]))
        elif not partial and entry["kind"] == "sqlite" and c["notnull"] and c["default"] is None:
            raise AutoAdminError(f"{_label(c['name'])} is required.")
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
    except sqlite3.IntegrityError as e:
        return 400, {"error": "The database refused that entry: " + str(e)[:160]}
    except sqlite3.OperationalError as e:
        return 409, {"error": "The database could not be changed right now: " + str(e)[:160]}
    except (OSError, ValueError) as e:
        return 500, {"error": "The data could not be read or saved: " + str(e)[:160]}


def _sqlite_op(entry: Dict[str, Any], action: Any, op: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    t = _q(entry["table"])
    names = [c["name"] for c in _editable(entry)]
    sel = ", ".join(["rowid AS __id"] + [_q(n) for n in names])
    con = _connect(entry["path"])
    try:
        if action == "list":
            rows = con.execute(f"SELECT {sel} FROM {t} ORDER BY rowid DESC LIMIT {MAX_ROWS}").fetchall()
            return 200, {"items": [_row_out(entry, r, r["__id"]) for r in rows]}
        if action == "create":
            data = _clean(entry, op.get("data") or {}, False)
            if data:
                cur = con.execute(f"INSERT INTO {t} ({', '.join(_q(k) for k in data)}) VALUES ({', '.join('?' for _ in data)})", list(data.values()))
            else:
                cur = con.execute(f"INSERT INTO {t} DEFAULT VALUES")
            con.commit()
            row = con.execute(f"SELECT {sel} FROM {t} WHERE rowid=?", (cur.lastrowid,)).fetchone()
            return 201, _row_out(entry, row, cur.lastrowid)
        if action not in ("update", "delete"):
            return 405, {"error": "That action is not available here."}
        rid = str(op.get("id", ""))
        if not rid.isdigit():
            return 404, {"error": "That entry no longer exists. Reload the page."}
        if action == "update":
            data = _clean(entry, op.get("data") or {}, True)
            if data:
                cur = con.execute(f"UPDATE {t} SET {', '.join(_q(k) + '=?' for k in data)} WHERE rowid=?", [*data.values(), int(rid)])
                con.commit()
                if cur.rowcount == 0:
                    return 404, {"error": "That entry no longer exists. Reload the page."}
            row = con.execute(f"SELECT {sel} FROM {t} WHERE rowid=?", (int(rid),)).fetchone()
            if row is None:
                return 404, {"error": "That entry no longer exists. Reload the page."}
            return 200, _row_out(entry, row, rid)
        if action == "delete":
            cur = con.execute(f"DELETE FROM {t} WHERE rowid=?", (int(rid),))
            con.commit()
            return (200, {"ok": True}) if cur.rowcount else (404, {"error": "That entry no longer exists. Reload the page."})
        return 405, {"error": "That action is not available here."}
    finally:
        con.close()


def _json_op(entry: Dict[str, Any], action: Any, op: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    rows = _read_json(entry["path"])
    if rows is None:
        return 404, {"error": "That file is not a list any more."}
    if action == "list":
        return 200, {"items": [_row_out(entry, r, i) for i, r in list(enumerate(rows))[:MAX_ROWS]]}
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
