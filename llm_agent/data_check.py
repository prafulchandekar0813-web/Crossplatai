"""Is the starter content really connected to what the app shows?

Seeding dummy content is not the end: the app's own database has to receive it and the app's pages or API have to serve it. After the app is started in the sandbox this module
decides, for every seeded list, whether any page or API the app answers contains the seeded entries, and counts the rows in the app's SQLite files as extra evidence.
Pure functions here; the tool in tools/registry.py starts the app and fetches the pages."""
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Tuple

MAX_ROUTES = 24


def seeded(files: Dict[str, bytes]) -> Dict[str, List[Dict[str, Any]]]:
    """{list name: entries} from content.seed.json (a dict of lists, or {"collections": {...}})."""
    try:
        raw = json.loads(files.get("content.seed.json", b"{}").decode("utf-8", "replace"))
    except ValueError:
        return {}
    raw = raw.get("collections", raw) if isinstance(raw, dict) else {}
    out = {}
    for name, items in (raw.items() if isinstance(raw, dict) else []):
        if isinstance(items, dict):
            items = items.get("items", [])
        if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
            out[str(name)] = items
    return out


def samples(items: List[Dict[str, Any]], n: int = 3) -> List[str]:
    """A few names that identify entries: the first text-like value of each entry, long enough not to match by accident."""
    out = []
    for it in items:
        for k in ("name", "title", "label", "code", "customer"):
            v = it.get(k)
            if isinstance(v, str) and len(v.strip()) >= 3:
                out.append(v.strip())
                break
        else:
            v = next((x for x in it.values() if isinstance(x, str) and len(x.strip()) >= 4), None)
            if v:
                out.append(v.strip())
        if len(out) >= n:
            break
    return out


def routes(files: Dict[str, bytes], names: List[str]) -> List[str]:
    """GET addresses worth fetching: the home page, routes declared in the app's code, and the usual spellings for each list."""
    found: List[str] = ["/"]
    for path, data in files.items():
        if path.endswith((".py", ".js", ".ts")) and "node_modules" not in path:
            text = data.decode("utf-8", "replace")
            for m in re.finditer(r"""(?:route|get)\(\s*['"](/[^'"<>{}:]*)['"]""", text):
                found.append(m.group(1))
            for m in re.finditer(r"""fetch\(\s*[`'"](/[^'"`$?]*)""", text):
                found.append(m.group(1))
            for m in re.finditer(r"""(?:route|get)\(\s*['"](/[^'"]*<[^'"]*)['"]""", text):          # /api/tutors/<int:tid>: try the first id
                found.append(re.sub(r"<[^>]+>", "1", m.group(1)))
    for n in names:
        singular = n[:-1] if n.endswith("s") else n
        found += [f"/api/{n}", f"/{n}", f"/api/{singular}", f"/api/v1/{n}", f"/{n}.json", f"/__wb/content/{n}.json"]
    out: List[str] = []
    for r in found:
        r = r.rstrip("/") or "/"
        if r not in out and not r.startswith(("/static", "/login", "/logout", "/register", "/signup", "/admin")):
            out.append(r)
    return out[:MAX_ROUTES]


def judge(seed: Dict[str, List[Dict[str, Any]]], answers: Dict[str, Tuple[Any, str]]) -> List[Dict[str, Any]]:
    """For each seeded list: the first answered address whose body contains its sample names."""
    out = []
    for name, items in seed.items():
        names = samples(items)
        hit, best = None, 0
        for route, (status, body) in answers.items():
            if not isinstance(status, int) or status >= 400:
                continue
            low = body.lower()
            n = sum(1 for s in names if s.lower() in low)
            if n > best:
                hit, best = route, n
        out.append({"list": name, "seeded": len(items), "checked_names": names, "connected": bool(hit and best >= min(2, len(names))), "served_at": hit, "names_found": best})
    return out


def database(root: Path) -> List[Dict[str, Any]]:
    """Tables and row counts of the SQLite files the app created in its folder (read only)."""
    out = []
    for f in list(root.rglob("*.db")) + list(root.rglob("*.sqlite")) + list(root.rglob("*.sqlite3")):
        if any(x in f.parts for x in ("node_modules", ".git", "venv", ".venv")) or f.stat().st_size > 50_000_000:
            continue
        try:
            con = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=2)
            try:
                for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                    out.append({"file": f.relative_to(root).as_posix(), "table": t, "rows": con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]})
            finally:
                con.close()
        except sqlite3.Error:
            continue
    return out[:40]


PERSONAL = re.compile(r"user|account|session|cart|order|payment|token|(?:^|_)logs?(?:$|_)|audit|message|notification|review|subscription|member|customer|invoice|address|wishlist|favourite|favorite"
                      r"|student|booking|appointment|enrol|registration|reservation|ticket|attendee|participant|applicant|subscriber|signup|checkout|purchase|transaction"
                      r"|rsvp|comment|feedback|inquiry|enquiry|submission|response|vote|visitor|client|patient|player|profile", re.I)
CREDENTIAL = re.compile(r"password|passwd|pwd_?hash|secret|api_?key|token", re.I)


def personal_tables(con: "sqlite3.Connection") -> set:
    """Tables that hold what the app's visitors create, so empty is normal: any table with a password-like column, and every table that points at one."""
    tables = [t for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
    mine = {t for t in tables if PERSONAL.search(t)}
    for t in tables:
        if any(CREDENTIAL.search(str(c[1])) for c in con.execute(f'PRAGMA table_info("{t}")').fetchall()):
            mine.add(t)
    for _ in range(3):                                           # a table that references a personal one (bookings -> students) is personal too
        for t in tables:
            if t not in mine and any(fk[2] in mine for fk in con.execute(f'PRAGMA foreign_key_list("{t}")').fetchall()):
                mine.add(t)
    return mine


def table_samples(root: Path, per_table: int = 3) -> Dict[str, List[str]]:
    """For a hand-written app (no content.seed.json): up to three short text values from the first rows of each content table, read only."""
    out: Dict[str, List[str]] = {}
    for f in list(root.rglob("*.db")) + list(root.rglob("*.sqlite")) + list(root.rglob("*.sqlite3")):
        if any(x in f.parts for x in ("node_modules", ".git", "venv", ".venv")) or f.stat().st_size > 50_000_000:
            continue
        try:
            con = sqlite3.connect(f"file:{f}?mode=ro", uri=True, timeout=2)
            try:
                skip = personal_tables(con)
                for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
                    if t in skip:
                        continue
                    vals: List[str] = []
                    for row in con.execute(f'SELECT * FROM "{t}" LIMIT {per_table}').fetchall():
                        vals += [v.strip() for v in row if isinstance(v, str) and 3 <= len(v.strip()) <= 60 and not v.strip().startswith(("http", "$2", "pbkdf2", "scrypt"))][:2]
                    out[t] = vals[:per_table * 2]
            finally:
                con.close()
        except sqlite3.Error:
            continue
    return out


def judge_tables(samples: Dict[str, List[str]], tables: List[Dict[str, Any]], answers: Dict[str, Tuple[Any, str]], login_walled: bool) -> List[str]:
    """Problems for an app with no seed file: a content table that is empty, or whose rows no page or API the app serves shows."""
    rows = {t["table"]: t["rows"] for t in tables}
    seen = "\n".join(text for _, text in answers.values())
    problems: List[str] = []
    for table, vals in samples.items():
        if rows.get(table, 0) == 0:
            problems.append(f"Table '{table}' has no rows after start-up. If the owner should see something there, seed sample rows when the app starts (only when the table is empty).")
        elif vals and not any(v in seen for v in vals):
            problems.append(f"Rows of '{table}' (for example {vals[0]!r}) do not appear in any page or API the app answered"
                            + (" (some pages are behind a login and were not checked)." if login_walled else ". Check that the page or API reads this table."))
    return problems


def advice(verdicts: List[Dict[str, Any]], tables: List[Dict[str, Any]], login_walled: bool) -> List[str]:
    """Problems in plain words, each with the likely fix."""
    probs = []
    names = {t["table"].lower(): t["rows"] for t in tables}
    for v in verdicts:
        if v["connected"]:
            continue
        n = v["list"].lower()
        rows = next((r for t, r in names.items() if t in (n, n.rstrip("s"), n + "s", "tbl_" + n)), None)
        if rows == 0:
            why = "its database table is EMPTY: the seed never loaded. Load content.seed.json into the table when the app starts (create the table, insert the entries if it has no rows)."
        elif rows:
            why = f"the table has {rows} rows, but no page or API the app answers shows them. Check that the route reads the right table and that the page renders what it returns."
        elif tables:
            why = "no database table named like this was found. Create the table and load the seed into it, and read it back in a route."
        else:
            why = "no database file was found and no page shows the entries. Create the database at start-up, load the seed into it, and serve it from a route the page uses."
        probs.append(f"List '{v['list']}': {v['seeded']} seeded entries are not visible in the running app: {why}" + (" (Some pages needed a login and were not checked.)" if login_walled else ""))
    return probs
