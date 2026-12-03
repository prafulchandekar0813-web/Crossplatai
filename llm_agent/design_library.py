"""The Managers' design library.

A Manager builds a design for ONE platform (Android or Windows) in the Designer dashboard: pages, each with elements placed exactly (position, size, colour,
shape) and what happens when they are used (events, see designs.py). Android and Windows designs are separate records; nothing is shared between them.
The assistant uses the READY designs as the reference for customers' apps (the `design_library` and `use_design` parts of the app tools): it keeps the layout
and the behaviour and changes only the brand name, colours, text and content. Customers never see or pick from the library.

A design's lists read conventional collections (`products`, `categories`...). `needs()` tells which collections and fields a design reads; `adapt()` maps them
onto the customer's own lists. In the Designer the lists show sample items (`sample_items`).
"""
import json
import re
import secrets
import time
from typing import Any, Dict, List, Optional, Tuple

from llm_agent import designs

KINDS = ("shop", "food", "booking", "service", "content", "other")
ID = re.compile(r"[a-f0-9]{10}")
SOURCE = re.compile(r"/__wb/content/([a-z0-9][a-z0-9_-]{0,39})\.json")

# What the Designer's editor offers as lists while a Manager designs (nothing is stored; the preview shows sample entries).
SCHEMA: List[Dict[str, Any]] = [
    {"name": "products", "label": "Products", "title": "name", "store": "platform", "fields": [
        {"key": "name", "label": "Name", "type": "text"}, {"key": "price", "label": "Price", "type": "price"}, {"key": "old_price", "label": "Old price", "type": "price"},
        {"key": "unit", "label": "Unit", "type": "text"}, {"key": "category", "label": "Category", "type": "select", "options": ["Fruit", "Dairy", "Bakery", "Drinks"]},
        {"key": "image", "label": "Picture", "type": "image"}]},
    {"name": "categories", "label": "Categories", "title": "name", "store": "platform", "fields": [
        {"key": "name", "label": "Name", "type": "text"}, {"key": "icon", "label": "Icon", "type": "text"}, {"key": "image", "label": "Picture", "type": "image"}]},
]
_SAMPLE_NAMES = ["Fresh item", "Popular pick", "House special", "Daily deal", "New arrival", "Best seller", "Family pack", "Chef's choice"]
_CATS = ["Fruit", "Dairy", "Bakery", "Drinks"]


def sample_items(name: str) -> List[Dict[str, Any]]:
    """Placeholder entries for the Designer's preview, so a Manager sees a filled screen."""
    if name == "categories":
        return [{"id": f"c{i}", "name": n, "icon": ic} for i, (n, ic) in enumerate(zip(_CATS + ["Snacks", "Frozen"], ["🍎", "🥛", "🥖", "🥤", "🍿", "🧊"]))]
    return [{"id": f"p{i}", "name": f"{_SAMPLE_NAMES[i % len(_SAMPLE_NAMES)]} {i + 1}", "price": 2 + i * 1.5, "old_price": (3 + i * 1.5) if i % 3 == 0 else "", "unit": "1 kg",
             "category": _CATS[i % len(_CATS)], "image": ""} for i in range(12)]


def needs(design: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """The lists a design reads: {collection: {"fields": [...], "filters": [...]}}, so the assistant can create them with the right fields."""
    out: Dict[str, Dict[str, Any]] = {}
    for p in design.get("pages", []):
        for e in p.get("elements", []):
            if e.get("type") == "custom" and e.get("name") == "cart":        # the cart writes the customer's orders: a private list of the app
                out.setdefault(str(e.get("orders") or "orders"), {"fields": ["customer", "phone", "address", "items", "total", "status"], "filters": [], "private": True})
            m = SOURCE.fullmatch(e.get("source", "")) if e.get("type") == "list" else None
            if m:
                c = out.setdefault(m.group(1), {"fields": [], "filters": []})
                for v in (e.get("fields") or {}).values():
                    if v and v not in c["fields"]:
                        c["fields"].append(v)
                if e.get("filter") and e["filter"] not in c["filters"]:
                    c["filters"].append(e["filter"])
                    if e["filter"] not in c["fields"]:
                        c["fields"].append(e["filter"])
    return out


def problems(design: Dict[str, Any]) -> List[str]:
    """Why a design is not ready to be used by the assistant (a Manager sees these before marking it ready)."""
    out: List[str] = []
    ids = {p["id"] for p in design.get("pages", [])}
    tabs = [p for p in design.get("pages", []) if p.get("tab")]
    if not design.get("pages"):
        return ["The design has no pages."]
    if len(design["pages"]) > 1 and not 2 <= len(tabs) <= 6:
        out.append("A design with several pages needs 2 to 6 pages marked as tabs.")
    for p in design["pages"]:
        if not p.get("elements"):
            out.append(f"The page “{p['title']}” is empty.")
        els = p.get("elements", [])
        for e in els:
            link = e.get("link", "")
            targets = [link] + [s.get("link", "") for s in e.get("slides", [])] + [a.get("page", "") and "page:" + a["page"] for ev in e.get("events", []) for a in ev.get("do", [])]
            for t in targets:
                if t and t.startswith("page:") and t[5:] not in ids:
                    out.append(f"On “{p['title']}”, {e['id']} opens a page that does not exist ({t[5:]}).")
        for i, a in enumerate(els):
            for b in els[i + 1:]:
                if a["type"] in ("box", "coupon") or b["type"] in ("box", "coupon"):
                    continue
                if a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"] and min(a["z"], b["z"]) == max(a["z"], b["z"]):
                    out.append(f"On “{p['title']}”, {a['id']} and {b['id']} overlap.")
    return out[:12]


def _clean_meta(name: Any, kind: Any, note: Any) -> Tuple[str, str, str]:
    name = str(name or "").strip()[:60]
    kind = kind if kind in KINDS else "other"
    return name, kind, str(note or "").strip()[:400]


class LibraryStore:
    def __init__(self, db) -> None:
        self.db = db
        self._seeded = False

    async def ensure_defaults(self) -> None:
        """Add the built-in designs that are missing (once per run). An edited one is never overwritten and a built-in is never deleted, so none comes back changed."""
        if self._seeded:
            return
        self._seeded = True
        from llm_agent import design_defaults
        have = {r["builtin"] for r in await self.db.fetchall("SELECT builtin FROM design_library WHERE builtin != ''")}
        for key, name, body in design_defaults.all_defaults():
            if key not in have:
                kind, platform = key.split("-")
                now = time.time()
                await self.db.execute("INSERT INTO design_library(id, owner_id, platform, name, kind, note, design, ready, builtin, created, updated) VALUES (?,?,?,?,?,?,?,1,?,?,?)",
                                      (secrets.token_hex(5), "system", platform, name, kind, design_defaults.KINDS[kind]["note"], json.dumps(designs.clean(body)), key, now, now))

    @staticmethod
    def _row(r: Any, full: bool = False) -> Dict[str, Any]:
        d = {"builtin": r["builtin"], "id": r["id"], "platform": r["platform"], "name": r["name"], "kind": r["kind"], "note": r["note"], "ready": bool(r["ready"]), "owner": r["owner_id"],
             "updated": r["updated"], "pages": len(json.loads(r["design"])["pages"])}
        if full:
            d["design"] = json.loads(r["design"])
        return d

    async def create(self, owner: str, platform: str, name: str, kind: str, note: str, design: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if platform not in designs.PLATFORMS:
            raise ValueError("The platform must be android or windows.")
        name, kind, note = _clean_meta(name, kind, note)
        if not name:
            raise ValueError("Give the design a name.")
        body = designs.clean(design) if design else designs.starter(platform)
        if not body:
            raise ValueError("That is not a valid design.")
        did, now = secrets.token_hex(5), time.time()
        await self.db.execute("INSERT INTO design_library(id, owner_id, platform, name, kind, note, design, ready, created, updated) VALUES (?,?,?,?,?,?,?,0,?,?)",
                              (did, owner, platform, name, kind, note, json.dumps(body), now, now))
        return await self.get(did)

    async def get(self, did: str) -> Optional[Dict[str, Any]]:
        if not ID.fullmatch(did or ""):
            return None
        await self.ensure_defaults()
        r = await self.db.fetchone("SELECT * FROM design_library WHERE id=?", (did,))
        return self._row(r, True) if r else None

    async def list(self, platform: str = "", kind: str = "", ready_only: bool = False) -> List[Dict[str, Any]]:
        await self.ensure_defaults()
        rows = await self.db.fetchall("SELECT * FROM design_library ORDER BY builtin = '' , updated DESC")
        return [self._row(r) for r in rows if (not platform or r["platform"] == platform) and (not kind or r["kind"] == kind) and (r["ready"] or not ready_only)]

    async def update(self, did: str, *, name: Any = None, kind: Any = None, note: Any = None, design: Any = None, ready: Optional[bool] = None) -> Dict[str, Any]:
        cur = await self.get(did)
        if not cur:
            raise KeyError("design")
        n, k, no = _clean_meta(cur["name"] if name is None else name, cur["kind"] if kind is None else kind, cur["note"] if note is None else note)
        if not n:
            raise ValueError("Give the design a name.")
        body = cur["design"]
        if design is not None:
            body = designs.clean(design)
            if not body:
                raise ValueError("That is not a valid design: it needs at least one page with an id.")
        want = cur["ready"] if ready is None else bool(ready)
        if want:
            found = problems(body)
            if found:
                if ready:
                    raise ValueError("Not ready yet: " + " ".join(found[:4]))
                want = False                                       # an edit that breaks a ready design takes it out of use until it is fixed
        await self.db.execute("UPDATE design_library SET name=?, kind=?, note=?, design=?, ready=?, updated=? WHERE id=?", (n, k, no, json.dumps(body), int(want), time.time(), did))
        return await self.get(did)

    async def delete(self, did: str) -> bool:
        cur = await self.get(did)
        if cur and cur["builtin"]:
            raise ValueError("A built-in design cannot be deleted. Take it out of use instead, or duplicate it and change the copy.")
        return await self.db.execute("DELETE FROM design_library WHERE id=?", (did,)) > 0


# ---------------------------------------------------------------- use in an app
def adapt(design: Dict[str, Any], *, brand: str = "", theme: Optional[Dict[str, Any]] = None, collections: Optional[Dict[str, str]] = None,
          fields: Optional[Dict[str, Dict[str, str]]] = None, texts: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """A copy of a Manager's design for a customer's app. Layout and events are kept as they are; only these change:
    theme colours and font (`theme`), the brand name in text elements and top bars (`brand` replaces the word {brand}), lists mapped to the app's own
    collections (`collections` {library name: app list name, or a backend route such as /api/products}, `fields` {library name: {library field: app field}}) and wording (`texts` {old text: new text})."""
    out = json.loads(json.dumps(design))
    out["theme"].update({k: v for k, v in (theme or {}).items() if k in ("brand", "bg", "text", "card", "radius", "font") and v})
    collections, fields, texts = collections or {}, fields or {}, texts or {}

    def event_words(evs: List[Dict[str, Any]]) -> None:
        for ev in evs or []:
            for a in ev.get("do", []):
                for k in ("text", "title", "button", "code"):
                    if a.get(k):
                        a[k] = words(a[k])
                for sub in (a.get("then") or []) + (a.get("else") or []):
                    event_words([{"do": [sub]}])

    def words(s: str) -> str:
        s = texts.get(s, s)
        return s.replace("{brand}", brand) if brand else s
    for p in out["pages"]:
        p["top"]["title"] = words(p["top"].get("title", ""))
        p["title"] = words(p["title"])
        event_words(p.get("events", []))
        for e in p["elements"]:
            event_words(e.get("events", []))
            for k in ("text", "label", "message"):
                if e.get(k):
                    e[k] = words(e[k])
            for sl in e.get("slides", []):
                for k in ("title", "text", "button"):
                    sl[k] = words(sl.get(k, ""))
            m = SOURCE.fullmatch(e.get("source", "")) if e.get("type") == "list" else None
            if m:
                lib = m.group(1)
                target = str(collections.get(lib, lib))
                e["source"] = target if target.startswith("/") else f"/__wb/content/{target}.json"       # a route of the app's own backend (an open-source project) or one of its lists
                mp = fields.get(lib, {})
                e["fields"] = {k: mp.get(v, v) for k, v in e.get("fields", {}).items()}
                if e.get("filter"):
                    e["filter"] = mp.get(e["filter"], e["filter"])
    return designs.clean(out)
