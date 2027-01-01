"""The look of an app's screens, one design per platform (Android, Windows), edited by the owner in the admin dashboard.

A design is plain data (see design_kit docs in the skill `design-kit`): a theme and pages; a page is a fixed top bar plus elements placed freely on a
scrolling canvas (x and width in percent of the screen width, so it fits every phone; y and height in pixels). The shared renderer
(web_ui/design/render.js) draws it in the app and in the editor. The owner's edits are a DRAFT; customers get the PUBLISHED copy only (Publish button).
The assistant's files ui.android.json / ui.windows.json only seed a design: once the owner has edited, a new version of the file never overwrites it.
"""
import hashlib
import json
import re
from typing import Any, Dict, List, Optional

PLATFORMS = ("android", "windows")
TYPES = ("text", "button", "image", "video", "banner", "list", "chips", "rail", "box", "coupon", "custom")
NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,29}")
COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})")
SOURCE = re.compile(r"/[A-Za-z0-9_./?=&%-]{0,199}")
LINK = re.compile(r"(?:page:[a-z0-9][a-z0-9_-]{0,29}|app:[A-Za-z0-9_-]{1,40}|https?://\S{1,280}|tel:[0-9+() -]{3,24}|mailto:\S{3,120})")
SRC = re.compile(r"(?:https?://\S{1,480}|/\S{1,480}|art:[^:\s]{1,12}(?::[^\n]{0,60})?)")
MAX_PAGES, MAX_ELEMENTS, MAX_BYTES = 12, 120, 300_000


def _s(v: Any, n: int) -> str:
    return str(v if v is not None else "").strip()[:n]


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return round(max(lo, min(hi, f)), 2) if f == f else default


def _color(v: Any) -> str:
    v = _s(v, 12)
    return v if COLOR.fullmatch(v) else ""


def _link(v: Any) -> str:
    v = _s(v, 300)
    return v if LINK.fullmatch(v) else ""


def _src(v: Any) -> str:
    v = _s(v, 500)
    return v if SRC.fullmatch(v) and not v.lower().startswith("//") else ""


def _style(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    out: Dict[str, Any] = {}
    for k in ("bg", "color"):
        if _color(raw.get(k)):
            out[k] = _color(raw[k])
    if "radius" in raw:
        out["radius"] = int(_num(raw["radius"], 0, 80, 0))
    if "size" in raw:
        out["size"] = int(_num(raw["size"], 8, 96, 16))
    if raw.get("weight") in (400, 500, 600, 700, 800):
        out["weight"] = raw["weight"]
    if raw.get("align") in ("left", "center", "right"):
        out["align"] = raw["align"]
    if "opacity" in raw:
        out["opacity"] = _num(raw["opacity"], 0.1, 1, 1)
    for k in ("bg2", "border"):                                    # a second colour makes a gradient; a border colour makes an outline
        if _color(raw.get(k)):
            out[k] = _color(raw[k])
    if "angle" in raw:
        out["angle"] = int(_num(raw["angle"], 0, 360, 135))
    if "bw" in raw:
        out["bw"] = int(_num(raw["bw"], 0, 8, 1))
    if "shadow" in raw:
        out["shadow"] = int(_num(raw["shadow"], 0, 3, 0))
    return out


ACTIONS = ("go", "back", "popup", "link", "filter", "show", "hide", "toggle", "toast", "call", "set", "if", "scroll")
EVENTS_ELEMENT, EVENTS_PAGE = ("tap",), ("open", "timer")
MAX_EVENTS, MAX_ACTIONS = 8, 10


def _action(raw: Any, depth: int = 0) -> Optional[Dict[str, Any]]:
    """One step of what happens (a fixed list: the renderer runs only these, never free code)."""
    if not isinstance(raw, dict) or raw.get("act") not in ACTIONS:
        return None
    a = raw["act"]
    a_: Dict[str, Any] = {"act": a}
    if a == "go":
        a_["page"] = _s(raw.get("page"), 30) if NAME.fullmatch(_s(raw.get("page"), 30)) else ""
    elif a == "popup":
        a_.update({"title": _s(raw.get("title"), 120), "text": _s(raw.get("text"), 300), "code": _s(raw.get("code"), 30), "button": _s(raw.get("button"), 40)})
    elif a == "link":
        a_["url"] = _link(raw.get("url"))
    elif a == "filter":
        a_["value"] = _s(raw.get("value"), 40)
    elif a in ("show", "hide", "toggle", "scroll"):
        a_["target"] = _s(raw.get("target"), 30) if NAME.fullmatch(_s(raw.get("target"), 30)) else ""
    elif a == "toast":
        a_["text"] = _s(raw.get("text"), 120)
    elif a == "call":
        a_["handler"] = _s(raw.get("handler"), 40) if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", _s(raw.get("handler"), 40)) else ""     # the app's own code: WB.handlers.<handler>
    elif a == "set":
        a_.update({"var": _s(raw.get("var"), 30) if NAME.fullmatch(_s(raw.get("var"), 30)) else "", "value": _s(raw.get("value"), 60)})
    elif a == "if":
        a_.update({"var": _s(raw.get("var"), 30) if NAME.fullmatch(_s(raw.get("var"), 30)) else "", "equals": _s(raw.get("equals"), 60)})
        a_["then"] = [x for x in (_action(i, depth + 1) for i in (raw.get("then") or [])[:MAX_ACTIONS]) if x] if depth < 1 else []
        a_["else"] = [x for x in (_action(i, depth + 1) for i in (raw.get("else") or [])[:MAX_ACTIONS]) if x] if depth < 1 else []
    return a_


def _events(raw: Any, allowed: tuple) -> List[Dict[str, Any]]:
    """What happens on a trigger: element: tap; page: open, timer (after N seconds)."""
    out: List[Dict[str, Any]] = []
    for ev in (raw or [])[:MAX_EVENTS] if isinstance(raw, list) else []:
        if not isinstance(ev, dict) or ev.get("on") not in allowed:
            continue
        do = [x for x in (_action(i) for i in (ev.get("do") or [])[:MAX_ACTIONS]) if x]
        if do:
            out.append({"on": ev["on"], **({"after": int(_num(ev.get("after"), 0, 3600, 5))} if ev["on"] == "timer" else {}), "do": do})
    return out


def _element(raw: Any, seen: set) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or raw.get("type") not in TYPES:
        return None
    eid = _s(raw.get("id"), 30)
    if not NAME.fullmatch(eid) or eid in seen:
        eid = f"e{len(seen) + 1}"
        while eid in seen:
            eid += "x"
    seen.add(eid)
    t = raw["type"]
    e: Dict[str, Any] = {"id": eid, "type": t, "x": _num(raw.get("x"), 0, 100, 0), "y": _num(raw.get("y"), 0, 20000, 0),
                         "w": _num(raw.get("w"), 2, 100, 100), "h": _num(raw.get("h"), 8, 4000, 48), "z": int(_num(raw.get("z"), 0, 50, 1)), "style": _style(raw.get("style"))}
    e["x"] = min(e["x"], 100 - min(e["w"], 100))
    ev = _events(raw.get("events"), EVENTS_ELEMENT)
    if ev:
        e["events"] = ev
    if raw.get("hidden"):
        e["hidden"] = True                                              # starts hidden: a show or toggle action reveals it
    for k, n in (("text", 2000), ("label", 80), ("code", 30), ("message", 300), ("name", 40)):
        if k in raw:
            e[k] = _s(raw[k], n)
    if "name" in e and not NAME.fullmatch(e["name"]):
        e["name"] = ""
    for k, fn in (("src", _src), ("link", _link)):
        if k in raw:
            e[k] = fn(raw[k])
    if t == "banner":
        slides = []
        for sl in (raw.get("slides") or [])[:12]:
            if isinstance(sl, dict):
                slides.append({"src": _src(sl.get("src")), "title": _s(sl.get("title"), 120), "text": _s(sl.get("text"), 300), "button": _s(sl.get("button"), 40),
                               "link": _link(sl.get("link")), "bg": _color(sl.get("bg")), "color": _color(sl.get("color"))})
        e["slides"] = slides
    if t in ("chips", "rail"):                                      # tapping one filters the lists of the page that have a "filter" field
        e["items"] = [_s(i, 40) for i in (raw.get("items") or [])[:30] if _s(i, 40)]
    if t == "list":
        src = _s(raw.get("source"), 200)
        e["source"] = src if SOURCE.fullmatch(src) and ".." not in src and not src.startswith("//") else ""      # never another site
        f = raw.get("fields") if isinstance(raw.get("fields"), dict) else {}
        e["fields"] = {k: _s(f.get(k), 40) for k in ("title", "sub", "price", "image", "link") if NAME.fullmatch(_s(f.get(k), 40).lower())}
        flt = _s(raw.get("filter"), 40)
        e["filter"] = flt if NAME.fullmatch(flt) else ""
        e["cols"], e["limit"], e["cardH"] = int(_num(raw.get("cols"), 1, 4, 2)), int(_num(raw.get("limit"), 1, 40, 6)), int(_num(raw.get("cardH"), 60, 400, 200))
        e["h"] = -(-e["limit"] // e["cols"]) * (e["cardH"] + 10)          # a list's height is known from its settings, so nothing placed below it overlaps
        e["add"] = bool(raw.get("add"))                                # an Add (to cart) button on every card
    if t == "custom":
        o = _s(raw.get("orders"), 40)                                   # the private list a built-in cart sends orders to
        e["orders"] = o if NAME.fullmatch(o) else ""
    if t == "coupon":
        e["delay"] = int(_num(raw.get("delay"), 0, 60, 3))
    return e


CHROME_ITEMS_HEADER, CHROME_ITEMS_FOOTER = 4, 5


def _chrome_item(raw: Any, pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One header or footer entry. It opens a page, scrolls to a section of a page (an anchor: no page of its own), or follows a link."""
    if not isinstance(raw, dict):
        return {}
    label = _s(raw.get("label") or raw.get("title"), 24)
    item: Dict[str, Any] = {"label": label, "icon": _s(raw.get("icon"), 4)}
    link = _link(raw.get("link") or raw.get("url"))
    anchor = _s(raw.get("anchor"), 40)
    pid = _s(raw.get("page"), 30)
    if anchor:
        pg = next((x for x in pages if x["id"] == pid), None) if pid else next((x for x in pages if any(e["id"] == anchor for e in x["elements"])), None)
        if not pg or not any(e["id"] == anchor for e in pg["elements"]):
            return {}
        item.update({"page": pg["id"], "anchor": anchor})
    elif pid:
        if not any(x["id"] == pid for x in pages):
            return {}
        item["page"] = pid
    elif link:
        item["link"] = link
    else:
        return {}
    return item if label or item["icon"] else {}


def _chrome(raw: Any, pages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The app's header and footer (the same on every page). header: {show, title, logo, bg, color, items}; footer: {show, style: tabs|text, text, bg, color, items}.
    No footer.items = the pages marked as tabs, as before."""
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Any] = {}
    h, f = raw.get("header"), raw.get("footer")
    if isinstance(h, dict):
        out["header"] = {"show": h.get("show", True) is not False, "title": _s(h.get("title"), 60), "logo": _s(h.get("logo"), 500) if (_src(h.get("logo")) or len(_s(h.get("logo"), 8)) <= 4) else "",
                         "bg": _color(h.get("bg")), "color": _color(h.get("color")),
                         "items": [i for i in (_chrome_item(x, pages) for x in (h.get("items") or [])[:CHROME_ITEMS_HEADER]) if i]}
    if isinstance(f, dict):
        out["footer"] = {"show": f.get("show", True) is not False, "style": "text" if f.get("style") == "text" else "tabs", "text": _s(f.get("text"), 160),
                         "bg": _color(f.get("bg")), "color": _color(f.get("color")),
                         "items": [i for i in (_chrome_item(x, pages) for x in (f.get("items") or [])[:CHROME_ITEMS_FOOTER]) if i]}
    return out


def clean(raw: Any) -> Dict[str, Any]:
    """A validated design from bytes, text or a dict; {} when it is not a design. Never raises."""
    try:
        data = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw) if isinstance(raw, (bytes, bytearray, str)) else raw
    except ValueError:
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list) or len(json.dumps(data)) > MAX_BYTES:
        return {}
    th = data.get("theme") if isinstance(data.get("theme"), dict) else {}
    theme = {"brand": _color(th.get("brand")) or "#3b5bdb", "bg": _color(th.get("bg")) or "#f5f6f8", "text": _color(th.get("text")) or "#15181d",
             "card": _color(th.get("card")) or "#ffffff", "radius": int(_num(th.get("radius"), 0, 40, 14)), "font": th.get("font") if th.get("font") in ("system", "serif", "rounded", "mono") else "system"}
    pages: List[Dict[str, Any]] = []
    for p in data["pages"][:MAX_PAGES]:
        if not isinstance(p, dict) or not NAME.fullmatch(_s(p.get("id"), 30)) or any(x["id"] == p["id"] for x in pages):
            continue
        top = p.get("top") if isinstance(p.get("top"), dict) else {}
        seen: set = set()
        els = [e for e in (_element(x, seen) for x in (p.get("elements") or [])[:MAX_ELEMENTS]) if e]
        pages.append({"id": p["id"], "title": _s(p.get("title"), 40) or p["id"].capitalize(), "icon": _s(p.get("icon"), 4), "tab": bool(p.get("tab")),
                      "top": {"show": top.get("show", True) is not False, "title": _s(top.get("title"), 60), "back": bool(top.get("back")), "bg": _color(top.get("bg")), "color": _color(top.get("color"))},
                      "elements": els, **({"events": _events(p.get("events"), EVENTS_PAGE)} if _events(p.get("events"), EVENTS_PAGE) else {})})
    ch = _chrome(data.get("chrome"), pages)
    return ({"theme": theme, "pages": pages, **({"chrome": ch} if ch else {})}) if pages else {}


def starter(platform: str) -> Dict[str, Any]:
    return clean({"theme": {}, "pages": [{"id": "home", "title": "Home", "icon": "🏠", "tab": True, "top": {"title": "Home"}, "elements": [
        {"id": "hello", "type": "text", "x": 5, "y": 20, "w": 90, "h": 40, "text": "Welcome", "style": {"size": 24, "weight": 700}}]}]})


def warnings(designs: Dict[str, Dict[str, Any]]) -> List[str]:
    """Pages that exist on one platform only: the owner is told before publishing."""
    have = {p: {pg["id"]: pg["title"] for pg in (designs.get(p) or {}).get("pages", [])} for p in PLATFORMS}
    out = []
    for a, b in (("android", "windows"), ("windows", "android")):
        if not have[a] or not have[b]:
            continue                                            # a platform with no design yet is not a mismatch (apps may target one platform)
        for pid, title in have[a].items():
            if pid not in have[b]:
                out.append(f"The page “{title}” exists on {a.capitalize()} but not on {b.capitalize()}. {b.capitalize()} users will not see it.")
    return out


class DesignStore:
    def __init__(self, db) -> None:
        self.db = db

    async def _row(self, app_id: str, platform: str) -> Optional[Dict[str, Any]]:
        r = await self.db.fetchone("SELECT * FROM app_designs WHERE app_id=? AND platform=?", (app_id, platform))
        return dict(r) if r else None

    async def seed(self, app_id: str, platform: str, raw: bytes) -> None:
        """From the project's ui.<platform>.json at deploy."""
        design = clean(raw or b"")
        if not design:
            return
        text, digest = json.dumps(design), hashlib.sha256(json.dumps(design, sort_keys=True).encode()).hexdigest()
        row = await self._row(app_id, platform)
        ids = json.dumps([p["id"] for p in design["pages"]])
        if row is None:
            await self.db.execute("INSERT INTO app_designs(app_id, platform, draft, published, seed_hash, seed_pages, edited) VALUES (?,?,?,?,?,?,0)", (app_id, platform, text, text, digest, ids))
        elif row["seed_hash"] != digest or row["draft"] != text:
            # The project file is the truth: owners no longer edit screens, so a new version replaces the stored design (also one an owner edited before that changed).
            await self.db.execute("UPDATE app_designs SET draft=?, seed_hash=?, seed_pages=?, edited=0 WHERE app_id=? AND platform=?", (text, digest, ids, app_id, platform))

    async def get(self, app_id: str, platform: str) -> Dict[str, Any]:
        row = await self._row(app_id, platform)
        if not row:
            return {"exists": False, "draft": {}, "pending": False}
        return {"exists": True, "draft": json.loads(row["draft"]), "pending": row["draft"] != row["published"]}

    async def published(self, app_id: str, platform: str) -> Dict[str, Any]:
        row = await self._row(app_id, platform)
        return json.loads(row["published"]) if row and row["published"] else {}

    async def save(self, app_id: str, platform: str, raw: Any) -> Dict[str, Any]:
        design = clean(raw)
        if not design:
            raise ValueError("That is not a valid design: it needs at least one page with an id.")
        text = json.dumps(design)
        await self.db.execute("INSERT INTO app_designs(app_id, platform, draft, published, edited) VALUES (?,?,?,'',1) ON CONFLICT(app_id, platform) DO UPDATE SET draft=excluded.draft, edited=1",
                              (app_id, platform, text))
        return design

    async def status(self, app_id: str) -> Dict[str, Any]:
        got = {p: await self.get(app_id, p) for p in PLATFORMS}
        return {"pending": any(g["pending"] for g in got.values()), "warnings": warnings({p: g["draft"] for p, g in got.items()}),
                "platforms": {p: {"exists": g["exists"], "pending": g["pending"]} for p, g in got.items()}}

    async def publish(self, app_id: str) -> int:
        n = 0
        for p in PLATFORMS:
            row = await self._row(app_id, p)
            if row and row["draft"] != row["published"]:
                await self.db.execute("UPDATE app_designs SET published=draft WHERE app_id=? AND platform=?", (app_id, p))
                n += 1
        return n

    async def delete_app(self, app_id: str) -> None:
        await self.db.execute("DELETE FROM app_designs WHERE app_id=?", (app_id,))
