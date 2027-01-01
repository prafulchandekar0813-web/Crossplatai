"""The app model: ONE description of an app (app.model.json) that the assistant edits through two tools, instead of keeping four files in agreement.

  app.model.json -> derive() -> admin.json (dashboard lists), content.seed.json (starter entries), ui.android.json / ui.windows.json (screens)

The derived files are what the platform already reads on Update, so nothing else changes; they are generated and locked against hand edits. A page, a list or an
entry exists in the model or it does not: the dashboard, the customer app and the assistant all see the same thing. Pure functions; the tools (tools/app_edit.py) do the file work.

Sections are the way to build screens: the assistant says "a hero, chips, a product grid" and the section stacks itself under the previous one, adapted to the
platform (a phone gets one column, a wide window gets more columns), so nobody does pixel arithmetic and nothing overlaps.
"""
import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from llm_agent import admin_kit, content, designs

MODEL_FILE = "app.model.json"
GENERATED = ("admin.json", "content.seed.json", "ui.android.json", "ui.windows.json")
VERSION = 1
GAP = 14


class ModelError(ValueError):
    """A sentence the assistant can act on, naming the operation that failed."""


def new(name: str = "", kind: str = "") -> Dict[str, Any]:
    return {"v": VERSION, "name": str(name)[:60], "kind": str(kind)[:40], "theme": designs.clean({"pages": [{"id": "x"}]})["theme"], "collections": [], "platforms": {}}


def load(raw: Any) -> Dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else raw)
    except (ValueError, AttributeError, TypeError):
        raise ModelError(f"{MODEL_FILE} is not valid JSON. It is edited only through app_edit; delete the file and call app_view to rebuild it from the generated files.")
    if not isinstance(data, dict) or not isinstance(data.get("platforms"), dict):
        raise ModelError(f"{MODEL_FILE} is not an app model.")
    m = new(data.get("name", ""), data.get("kind", ""))
    m["theme"] = {**m["theme"], **(data.get("theme") if isinstance(data.get("theme"), dict) else {})}
    m["collections"] = [c for c in data.get("collections", []) if isinstance(c, dict)]
    m["platforms"] = {p: _platform(v) for p, v in data["platforms"].items() if p in designs.PLATFORMS and isinstance(v, dict)}
    return m


def _platform(v: Dict[str, Any]) -> Dict[str, Any]:
    """A platform's pages; its own theme when it was made from a Manager's design (Android and Windows designs may differ); where the design came from."""
    out: Dict[str, Any] = {"pages": list(v.get("pages", []))}
    if isinstance(v.get("chrome"), dict) and v["chrome"]:
        out["chrome"] = v["chrome"]
    if isinstance(v.get("theme"), dict):
        out["theme"] = designs.clean({"theme": v["theme"], "pages": [{"id": "x"}]})["theme"]
    if isinstance(v.get("from"), dict):
        out["from"] = {"id": str(v["from"].get("id", ""))[:20], "name": str(v["from"].get("name", ""))[:60]}
    return out


def dump(model: Dict[str, Any]) -> str:
    return json.dumps(model, ensure_ascii=False, indent=1) + "\n"


def from_files(files: Dict[str, bytes]) -> Optional[Dict[str, Any]]:
    """An app that has the generated files but no model yet (built before the model existed): rebuild the model from them."""
    schema = admin_kit.parse(files.get("admin.json"))
    uis = {p: designs.clean(files[f"ui.{p}.json"]) for p in designs.PLATFORMS if f"ui.{p}.json" in files}
    uis = {p: d for p, d in uis.items() if d}
    if not schema and not uis:
        return None
    m = new()
    m["name"] = re.sub(r"\s*admin$", "", schema.get("title", ""), flags=re.I)
    try:
        seed = json.loads(files.get("content.seed.json", b"{}").decode("utf-8", "replace"))
    except ValueError:
        seed = {}
    for c in schema.get("collections", []):
        if c.get("store") == "platform":
            m["collections"].append({"name": c["name"], "label": c["label"], "title": c["title"], "fields": c["fields"], **({"private": True} if c.get("private") else {}),
                                     "items": [i for i in (seed.get(c["name"]) or []) if isinstance(i, dict)]})
    if uis:
        m["theme"] = next(iter(uis.values()))["theme"]
    m["platforms"] = {p: {"pages": d["pages"], **({"theme": d["theme"]} if d["theme"] != m["theme"] else {}), **({"chrome": d["chrome"]} if d.get("chrome") else {})} for p, d in uis.items()}
    return m


def derive(model: Dict[str, Any]) -> Dict[str, str]:
    """The files the platform reads. Platform-kept lists only: the app's own data (orders, accounts) is code, not model."""
    out: Dict[str, str] = {}
    cols = model.get("collections", [])
    if cols:
        out["admin.json"] = json.dumps({"title": f"{model.get('name') or 'App'} admin", "collections": [
            {"name": c["name"], "label": c.get("label") or c["name"].capitalize(), "title": c.get("title", ""), "store": "platform", "fields": c["fields"], **({"private": True} if c.get("private") else {})} for c in cols]}, indent=1) + "\n"
        seed = {c["name"]: c["items"] for c in cols if c.get("items")}
        if seed:
            out["content.seed.json"] = json.dumps(seed, ensure_ascii=False, indent=1) + "\n"
    for p, v in model.get("platforms", {}).items():
        out[f"ui.{p}.json"] = json.dumps({"theme": v.get("theme") or model["theme"], "pages": v["pages"], **({"chrome": v["chrome"]} if v.get("chrome") else {})}, ensure_ascii=False, indent=1) + "\n"
    return out


# ---------------------------------------------------------------- sections
def _bottom(page: Dict[str, Any]) -> int:
    return max([e["y"] + e["h"] for e in page["elements"]] or [0])


def _s(v: Any, n: int = 300) -> str:
    return str(v if v is not None else "").strip()[:n]


def _collection(model: Dict[str, Any], name: str, op: str) -> Dict[str, Any]:
    c = next((c for c in model["collections"] if c["name"] == name), None)
    if not c:
        known = ", ".join(x["name"] for x in model["collections"]) or "none yet"
        raise ModelError(f"{op}: there is no list named {name!r} (lists: {known}). Create it first with add_collection.")
    return c


def _choices(c: Dict[str, Any], by: str, op: str) -> List[str]:
    """The values chips or a rail offer for filtering: the options of a select field (or the distinct values already used by a text field)."""
    f = next((f for f in c["fields"] if f["key"] == by), None)
    if not f or f["type"] not in ("select", "text"):
        have = ", ".join(f"{x['key']} ({x['type']})" for x in c["fields"] if x["type"] in ("select", "text"))
        raise ModelError(f"{op}: 'by' must be a select or text field of {c['name']!r} (for example a field 'category' of type select with options). Fields you can use: {have or 'none'}.")
    vals = f.get("options") or sorted({str(i.get(by, "")) for i in c["items"] if i.get(by)})
    if not vals:
        raise ModelError(f"{op}: {c['name']!r} has no values for {by!r} yet. Give the select field options, or add entries that use it.")
    return [str(v)[:40] for v in vals][:30]


def _field(c: Dict[str, Any], *types: str, skip: Tuple[str, ...] = ()) -> str:
    return next((f["key"] for f in c["fields"] if f["type"] in types and f["key"] not in skip), "")


def section(model: Dict[str, Any], tpl: str, p: Dict[str, Any], wide: bool) -> List[Dict[str, Any]]:
    """The elements of one section, y relative to its own top (0). x and w are percent of the screen width."""
    x, w = (6, 88) if wide else (4, 92)
    link = _s(p.get("link"))
    if tpl == "heading":
        return [{"type": "text", "x": x, "y": 0, "w": w, "h": 44 if wide else 38, "text": _s(p.get("text"), 120), "style": {"size": 30 if wide else 24, "weight": 800, "align": p.get("align") or "left"}}]
    if tpl == "text":
        t = _s(p.get("text"), 1500)
        return [{"type": "text", "x": x, "y": 0, "w": w, "h": max(30, 26 * (len(t) // (80 if wide else 36) + 1 + t.count("\n"))), "text": t, "style": {"size": int(p.get("size") or 16), "align": p.get("align") or "left"}}]
    if tpl in ("hero", "banners"):
        slides = p.get("slides") if isinstance(p.get("slides"), list) else [{k: p.get(k) for k in ("title", "text", "button", "link", "src", "bg", "color")}]
        return [{"type": "banner", "x": x, "y": 0, "w": w, "h": int(p.get("height") or ((280 if wide else 190) if tpl == "hero" else (200 if wide else 140))), "slides": slides}]
    if tpl == "chips":
        items = [_s(i, 40) for i in (p.get("items") or [])][:30]
        if p.get("collection") or p.get("by"):                       # the chips are the choices of a field of a list: tapping one filters that list on this page
            items = ["All"] + _choices(_collection(model, _s(p.get("collection"), 40), "chips"), _s(p.get("by"), 40), "chips")
        return [{"type": "chips", "x": x, "y": 0, "w": w, "h": 42, "items": items}]
    if tpl == "rail_grid":
        c = _collection(model, _s(p.get("collection"), 40), tpl)
        by = _s(p.get("by"), 40)
        items = ["All"] + _choices(c, by, tpl) if by else [_s(i, 40) for i in (p.get("items") or [])][:30]
        cols = int(p.get("cols") or (3 if wide else 2))
        fields = {"title": c.get("title") or c["fields"][0]["key"], "image": _field(c, "image"), "price": _field(c, "price", "number"), "sub": _field(c, "text", skip=(c.get("title", ""),))}
        card = int(p.get("card_height") or (240 if wide else 200))
        limit = int(p.get("limit") or 12)
        lw = 18 if wide else 24
        rows = -(-limit // cols)
        return [{"type": "rail", "x": 2, "y": 0, "w": lw, "h": min(rows * (card + 10), max(240, len(items) * 52 + 10)), "items": items},
                {"type": "list", "x": 2 + lw + 2, "y": 0, "w": 100 - (2 + lw + 2) - 2, "source": f"/__wb/content/{c['name']}.json", "fields": {k: v for k, v in fields.items() if v},
                 "cols": cols, "limit": limit, "cardH": card, "filter": by, "add": bool(p.get("add", "price" in fields))}]
    if tpl in ("grid", "categories"):
        c = _collection(model, _s(p.get("collection"), 40), tpl)
        cat = tpl == "categories"
        fields = {"title": c.get("title") or (c["fields"][0]["key"] if c["fields"] else ""), "image": _field(c, "image")}
        if not cat:
            fields.update({"price": _field(c, "price", "number"), "sub": _field(c, "text", skip=(fields["title"],))})
        cols = int(p.get("cols") or (5 if cat and wide else 4 if cat or wide else 2))
        by = _s(p.get("by"), 40)
        if by:
            _choices(c, by, tpl)
        return [{"type": "list", "x": x, "y": 0, "w": w, "source": f"/__wb/content/{c['name']}.json", "fields": {k: v for k, v in fields.items() if v},
                 "cols": cols, "limit": int(p.get("limit") or (cols * (2 if cat else 3))), "cardH": int(p.get("card_height") or (130 if cat else 250 if wide else 210)), "filter": by,
                 "add": bool(p.get("add", not cat and "price" in fields))}]
    if tpl == "cart":
        name = _s(p.get("collection") or "orders", 40)
        if not any(c["name"] == name for c in model["collections"]):
            model["collections"].append({"name": name, "label": "Orders", "title": "customer", "private": True, "items": [], "fields": [
                {"key": "customer", "label": "Customer", "type": "text", "required": True}, {"key": "phone", "label": "Phone", "type": "text", "required": False},
                {"key": "address", "label": "Address", "type": "longtext", "required": False}, {"key": "items", "label": "Items", "type": "longtext", "required": False},
                {"key": "total", "label": "Total", "type": "price", "required": False},
                {"key": "status", "label": "Status", "type": "select", "required": False, "options": ["New", "Preparing", "On the way", "Done", "Cancelled"]}]})
        return [{"type": "custom", "name": "cart", "orders": name, "x": x, "y": 0, "w": w, "h": 560 if not wide else 600}]
    if tpl == "button":
        return [{"type": "button", "x": x if wide else 10, "y": 0, "w": 40 if wide else 80, "h": 48, "label": _s(p.get("label") or p.get("text"), 60), "link": link}]
    if tpl == "image":
        return [{"type": "image", "x": x, "y": 0, "w": w, "h": int(p.get("height") or (320 if wide else 200)), "src": _s(p.get("src"), 500), "link": link}]
    if tpl == "video":
        return [{"type": "video", "x": x, "y": 0, "w": w, "h": int(p.get("height") or (360 if wide else 200)), "src": _s(p.get("src"), 500)}]
    if tpl == "cta":
        return [{"id": "cta-bg", "type": "box", "x": x, "y": 0, "w": w, "h": 150, "style": {"bg": p.get("bg") or model["theme"]["brand"], "radius": 20}},
                {"type": "text", "x": x + 4, "y": 18, "w": w - 8, "h": 40, "text": _s(p.get("title"), 100), "style": {"size": 22, "weight": 800, "color": "#ffffff", "align": "center"}, "z": 2},
                {"type": "button", "x": 30, "y": 82, "w": 40, "h": 46, "label": _s(p.get("button") or "Order now", 40), "link": link, "style": {"bg": "#ffffff", "color": "#111111"}, "z": 2}]
    if tpl == "info":
        lines = [_s(i, 120) for i in (p.get("lines") or [])][:8]
        out = [{"type": "text", "x": x, "y": 0, "w": w, "h": 26 * max(1, len(lines)) + 8, "text": "\n".join(lines), "style": {"size": 16}}]
        if p.get("phone"):
            out.append({"type": "button", "x": x, "y": out[0]["h"] + 10, "w": 50 if wide else 70, "h": 46, "label": _s(p.get("phone_label") or "Call us", 40), "link": "tel:" + _s(p["phone"], 24)})
        return out
    if tpl == "coupon":
        return [{"type": "coupon", "x": x, "y": 0, "w": 50, "h": 40, "text": _s(p.get("title") or "A gift for you", 80), "message": _s(p.get("message"), 200), "code": _s(p.get("code"), 30), "delay": int(p.get("delay") or 3)}]
    if tpl == "spacer":
        return [{"type": "box", "x": 0, "y": 0, "w": 100, "h": int(p.get("height") or 30), "style": {"bg": "#00000000"}}]
    raise ModelError(f"add_section: unknown template {tpl!r}. Templates: {', '.join(TEMPLATES)}.")


TEMPLATES = ("hero", "banners", "chips", "heading", "text", "grid", "categories", "rail_grid", "cart", "button", "image", "video", "cta", "info", "coupon", "spacer")


def _new_id(page: Dict[str, Any], base: str) -> str:
    taken = {e["id"] for e in page["elements"]}
    base = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")[:20] or "el"
    i, eid = 1, base
    while eid in taken:
        i += 1
        eid = f"{base}-{i}"
    return eid


def _norm(e: Dict[str, Any]) -> Dict[str, Any]:
    """The element as the platform will read it (sizes and limits applied, a list's height computed)."""
    got = designs.clean({"pages": [{"id": "x", "elements": [e]}]})["pages"][0]["elements"]
    if not got:
        raise ModelError(f"an element of type {e.get('type')!r} is not valid (types: {', '.join(designs.TYPES)}).")
    return got[0]


def _place(page: Dict[str, Any], els: List[Dict[str, Any]], at: Any, tpl: str) -> List[str]:
    """Stack the section under the page's content (at 'end'), or above it ('top') pushing the rest down."""
    taken = {e["id"] for e in page["elements"]}
    placed: List[Dict[str, Any]] = []
    for e in els:
        base = re.sub(r"[^a-z0-9]+", "-", str(e.get("id") or (tpl if e["type"] == "list" else e["type"])).lower()).strip("-")[:20] or "el"
        eid, n = base, 1
        while eid in taken:
            n += 1
            eid = f"{base}-{n}"
        taken.add(eid)
        placed.append(_norm({**e, "id": eid}))
    first = min(e["y"] for e in placed)
    height = max(e["y"] + e["h"] for e in placed) - first
    if at == "top":
        for e in page["elements"]:
            e["y"] = round(e["y"] + height + GAP, 2)
        start = 12
    else:
        start = (_bottom(page) + GAP) if page["elements"] else 12
    for e in placed:
        e["y"] = round(start + (e["y"] - first), 2)
        page["elements"].append(e)
    return [e["id"] for e in placed]


# ---------------------------------------------------------------- operations
def _targets(model: Dict[str, Any], op: Dict[str, Any], name: str) -> List[str]:
    want = op.get("platform", "both")
    have = list(model["platforms"])
    if not have:
        raise ModelError(f"{name}: the app has no platform yet. Start with set_app and platforms: [\"android\"] or [\"android\", \"windows\"].")
    if want in ("both", "all", None, ""):
        return have
    if want not in designs.PLATFORMS:
        raise ModelError(f"{name}: platform must be android, windows or both.")
    if want not in have:
        raise ModelError(f"{name}: this app has no {want} design. Add it with set_app platforms: {json.dumps(have + [want])}.")
    return [want]


def _page(model: Dict[str, Any], platform: str, pid: str, name: str) -> Dict[str, Any]:
    pg = next((p for p in model["platforms"][platform]["pages"] if p["id"] == pid), None)
    if not pg:
        have = ", ".join(p["id"] for p in model["platforms"][platform]["pages"]) or "none"
        raise ModelError(f"{name}: {platform} has no page {pid!r} (pages: {have}). Create it with add_page.")
    return pg


def _norm_page(raw: Dict[str, Any]) -> Dict[str, Any]:
    return designs.clean({"pages": [raw]})["pages"][0] if designs.NAME.fullmatch(_s(raw.get("id"), 30)) else {}


def _blank_page(pid: str, title: str, icon: str = "", tab: bool = False, back: bool = False) -> Dict[str, Any]:
    return {"id": pid, "title": title or pid.capitalize(), "icon": icon, "tab": tab, "top": {"show": True, "title": title or pid.capitalize(), "back": back, "bg": "", "color": ""}, "elements": []}


def _op_shape(op: Dict[str, Any]) -> Dict[str, Any]:
    """Accept the shapes models write: {"op": "x", ...}, {"type": "x", ...}, {"action": "x", ...}, {"set_app": {...}} and a kebab/camel name."""
    if "op" not in op:
        for k in ("type", "action", "operation", "name_op"):
            if isinstance(op.get(k), str) and _canon(op[k]) in OPS:
                return {**{x: y for x, y in op.items() if x != k}, "op": _canon(op[k])}
        if len(op) == 1:
            k, v = next(iter(op.items()))
            if _canon(k) in OPS and isinstance(v, dict):
                return {**v, "op": _canon(k)}
    elif isinstance(op["op"], str) and op["op"] not in OPS and _canon(op["op"]) in OPS:
        return {**op, "op": _canon(op["op"])}
    return op


def _canon(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", re.sub(r"([a-z])([A-Z])", r"\1_\2", str(name)).lower()).strip("_")


def apply(model: Dict[str, Any], ops: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[str]]:
    """All operations or none. Returns the new model and one plain sentence per operation."""
    m, notes = copy.deepcopy(model), []
    if not isinstance(ops, list) or not ops:
        raise ModelError("ops must be a list with at least one operation, for example [{\"op\": \"set_app\", \"name\": \"Chai\", \"platforms\": [\"android\"]}].")
    for i, op in enumerate(ops[:40]):
        if not isinstance(op, dict):
            raise ModelError(f"Operation {i + 1} is not an object.")
        op = _op_shape(op)
        name = str(op.get("op", ""))
        fn = OPS.get(name)
        if not fn:
            raise ModelError(f"Operation {i + 1}: unknown op {name!r}. Ops: {', '.join(OPS)}.")
        try:
            notes.append(fn(m, op))
        except ModelError as e:
            raise ModelError(f"Operation {i + 1} ({name}) failed, nothing was changed: {e}")
        except (TypeError, KeyError, ValueError, AttributeError, IndexError) as e:
            raise ModelError(f"Operation {i + 1} ({name}) failed, nothing was changed: a value has the wrong shape ({type(e).__name__}). Check the example for this op in the tool description and send it again.")
    return m, notes


def _set_app(m, op):
    if "name" in op:
        m["name"] = _s(op["name"], 60)
    if "kind" in op:
        m["kind"] = _s(op["kind"], 40)
    if isinstance(op.get("theme"), str):
        op = {**op, "theme": {"brand": op["theme"]}}
    if isinstance(op.get("theme"), dict):
        op = {**op, "theme": {({"primary": "brand", "accent": "brand", "color": "brand", "colour": "brand", "background": "bg", "surface": "card"}.get(k, k)): v for k, v in op["theme"].items()}}
        m["theme"] = designs.clean({"theme": {**m["theme"], **op["theme"]}, "pages": [{"id": "x"}]})["theme"]
        for v in m["platforms"].values():                                  # a platform with its own theme (from a Manager's design) takes the same changes
            if v.get("theme"):
                v["theme"] = designs.clean({"theme": {**v["theme"], **op["theme"]}, "pages": [{"id": "x"}]})["theme"]
    done = []
    if "platforms" in op:
        raw_p = op["platforms"] if isinstance(op["platforms"], list) else re.split(r"[ ,/&+]+|\band\b", str(op["platforms"]).lower()) if op["platforms"] else []
        raw_p = [x for p in raw_p for x in (designs.PLATFORMS if str(p).strip().lower() in ("both", "all") else [str(p).strip().lower()])]
        want = [p for p in raw_p if p in designs.PLATFORMS]
        if not want:
            raise ModelError("platforms must list android and/or windows.")
        for p in want:
            if p not in m["platforms"]:
                m["platforms"][p] = {"pages": [_blank_page("home", "Home", "🏠", True)]}
                done.append(f"{p} added with a Home page")
        for p in [p for p in m["platforms"] if p not in want]:
            del m["platforms"][p]
            done.append(f"{p} removed")
    return "App settings saved" + (": " + ", ".join(done) if done else "")


TYPE_ALIAS = {"string": "text", "str": "text", "varchar": "text", "textarea": "longtext", "description": "longtext", "paragraph": "longtext", "int": "number", "integer": "number", "float": "number", "decimal": "number",
              "money": "price", "currency": "price", "cost": "price", "bool": "toggle", "boolean": "toggle", "checkbox": "toggle", "switch": "toggle", "dropdown": "select", "choice": "select", "enum": "select",
              "photo": "image", "picture": "image", "img": "image", "link": "url", "website": "url", "datetime": "date", "colour": "color"}


def _norm_fields(raw: Any) -> Any:
    """Models write fields in many shapes: {"name": "text"}, ["name", "price"], [{"name": "title", "type": "string"}]. Accept them all and say nothing; return the shape the rest expects."""
    if isinstance(raw, dict):
        raw = [{"key": k, "type": v} if isinstance(v, str) else {"key": k, **(v if isinstance(v, dict) else {})} for k, v in raw.items()]
    if not isinstance(raw, list):
        return raw
    out = []
    for f in raw:
        if isinstance(f, str):
            f = {"key": f, "type": "price" if f in ("price", "cost", "total") else "image" if f in ("image", "photo", "picture") else "text"}
        if not isinstance(f, dict):
            return raw
        f = dict(f)
        if "key" not in f:
            f["key"] = f.pop("name", None) or f.pop("field", None) or f.pop("id", None) or ""
        key = re.sub(r"[^a-z0-9_-]+", "_", str(f["key"]).strip().lower()).strip("_")[:30]
        f["key"] = key
        t = str(f.get("type") or "text").strip().lower()
        f["type"] = TYPE_ALIAS.get(t, t)
        if f["type"] == "select" and not f.get("options") and isinstance(f.get("choices"), list):
            f["options"] = f.pop("choices")
        out.append(f)
    return out


def _add_collection(m, op):
    name = _s(op.get("name"), 40)
    if not admin_kit.NAME.fullmatch(name):
        raise ModelError(f"the list name {name!r} must be lowercase letters, numbers, - or _ (for example dishes).")
    old = next((c for c in m["collections"] if c["name"] == name), None)
    if old and old.get("private") and not old["items"]:
        op = {**op, "replace": True}                                       # the orders list a Manager's design made for its cart: yours takes its place instead of clashing
    if old and not op.get("replace"):
        raise ModelError(f"the list {name!r} already exists. Use add_items to add entries, or replace: true to rebuild it.")
    parsed = admin_kit.parse(json.dumps({"collections": [{"name": name, "label": op.get("label"), "title": op.get("title"), "store": "platform", "private": bool(op.get("private")), "fields": _norm_fields(op.get("fields"))}]}).encode())
    if not parsed:
        raise ModelError("fields must be a list like [{\"key\": \"name\", \"type\": \"text\", \"required\": true}, {\"key\": \"price\", \"type\": \"price\"}, {\"key\": \"photo\", \"type\": \"image\"}]. "
                         f"Types: {', '.join(admin_kit.TYPES)}. Keys: lowercase letters, numbers, - or _.")
    c = parsed["collections"][0]
    entry = {"name": c["name"], "label": c["label"], "title": c["title"], "fields": c["fields"], "items": []}
    if op.get("private"):
        entry["private"] = True
    m["collections"] = [x for x in m["collections"] if x["name"] != name] + [entry]
    msg = f"List {name!r} created with {len(c['fields'])} fields"
    if op.get("items"):
        msg += "; " + _add_items(m, {"collection": name, "items": op["items"]})
    return msg


def _add_items(m, op):
    c = _collection(m, _s(op.get("collection"), 40), "add_items")
    rows, bad, ok = op.get("items"), [], 0
    if not isinstance(rows, list) or not rows:
        raise ModelError("items must be a list of entries using the list's field keys.")
    have = {str(i.get(c["title"], "")).strip().lower() for i in c["items"]}
    for n, r in enumerate(rows[:200]):
        try:
            item = content.clean_item(c, r, lenient=True)
        except ValueError as e:
            bad.append(f"#{n + 1}: {e}")
            continue
        item.pop("sample", None)
        key = str(item.get(c["title"], "")).strip().lower()
        if key in have:
            bad.append(f"#{n + 1}: {item.get(c['title'])!r} is already in the list")
            continue
        have.add(key)
        c["items"].append(item)
        ok += 1
    if not ok:
        raise ModelError(f"no entry was accepted ({'; '.join(bad[:3])}). The title field of {c['name']!r} is {c['title']!r}; every entry needs it.")
    return f"{ok} entries added to {c['name']!r} (now {len(c['items'])})" + (f"; skipped {len(bad)}: {'; '.join(bad[:2])}" if bad else "")


def _set_items(m, op):
    c = _collection(m, _s(op.get("collection"), 40), "set_items")
    c["items"] = []
    return _add_items(m, {"collection": c["name"], "items": op.get("items")})


def _remove_collection(m, op):
    c = _collection(m, _s(op.get("name"), 40), "remove_collection")
    users = [f"{p}/{pg['id']}/{e['id']}" for p, v in m["platforms"].items() for pg in v["pages"] for e in pg["elements"] if e["type"] == "list" and e.get("source") == f"/__wb/content/{c['name']}.json"]
    if users and not op.get("force"):
        raise ModelError(f"screens still show {c['name']!r} ({', '.join(users[:4])}). Remove those sections first or pass force: true to remove them with it.")
    for v in m["platforms"].values():
        for pg in v["pages"]:
            pg["elements"] = [e for e in pg["elements"] if not (e["type"] == "list" and e.get("source") == f"/__wb/content/{c['name']}.json")]
    m["collections"] = [x for x in m["collections"] if x is not c]
    return f"List {c['name']!r} removed" + (f" with {len(users)} section(s) that showed it" if users else "")


def _add_page(m, op):
    pid = _s(op.get("id"), 30)
    if not designs.NAME.fullmatch(pid):
        raise ModelError(f"the page id {pid!r} must be lowercase letters, numbers, - or _ (for example offers).")
    out = []
    for p in _targets(m, op, "add_page"):
        if any(x["id"] == pid for x in m["platforms"][p]["pages"]):
            raise ModelError(f"{p} already has a page {pid!r}. Use set_page or add_section to change it.")
        if len(m["platforms"][p]["pages"]) >= designs.MAX_PAGES:
            raise ModelError(f"an app can have {designs.MAX_PAGES} pages at most.")
        pg = _blank_page(pid, _s(op.get("title"), 40), _s(op.get("icon"), 4), bool(op.get("tab")), bool(op.get("back", not op.get("tab"))))
        if isinstance(op.get("top"), dict):
            pg["top"] = {**pg["top"], **{k: v for k, v in op["top"].items() if k in ("show", "title", "back", "bg", "color")}}
        m["platforms"][p]["pages"].append(pg)
        for s in (op.get("sections") or []):
            if not isinstance(s, dict):
                raise ModelError("every section must be an object like {\"template\": \"hero\", \"title\": \"...\"}.")
            _place(pg, section(m, _s(s.get("template"), 20), s, p == "windows"), "end", _s(s.get("template"), 20))
        out.append(p)
    return f"Page {pid!r} added to {', '.join(out)}" + (" (bottom tabs / sidebar)" if op.get("tab") else "")


def _set_page(m, op):
    pid, out = _s(op.get("id"), 30), []
    for p in _targets(m, op, "set_page"):
        pg = _page(m, p, pid, "set_page")
        if "title" in op:
            pg["title"] = _s(op["title"], 40) or pg["title"]
        for k in ("icon",):
            if k in op:
                pg[k] = _s(op[k], 4)
        if "tab" in op:
            pg["tab"] = bool(op["tab"])
        if isinstance(op.get("top"), dict):
            pg["top"] = {**pg["top"], **{k: v for k, v in op["top"].items() if k in ("show", "title", "back", "bg", "color")}}
        out.append(p)
    return f"Page {pid!r} updated on {', '.join(out)}"


def _set_chrome(m, op):
    """The header and footer of the whole app. Items open a page, scroll to a section (anchor) or follow a link; only what is listed is shown."""
    out = []
    for p in _targets(m, op, "set_chrome"):
        pages = m["platforms"][p]["pages"]
        raw = {k: op[k] for k in ("header", "footer") if isinstance(op.get(k), dict)}
        if not raw:
            raise ModelError("set_chrome needs header and/or footer, for example footer: {items: [{label: \"Home\", icon: \"🏠\", page: \"home\"}, {label: \"Contact\", icon: \"✉️\", anchor: \"contact\"}]}.")
        for part, items in ((k, v.get("items") or []) for k, v in raw.items()):
            for i, it in enumerate(items):
                if isinstance(it, dict) and designs._chrome_item(it, pages) == {}:
                    ids = ", ".join(f"{pg['id']}:{e['id']}" for pg in pages for e in pg["elements"])[:600]
                    raise ModelError(f"{part} item {i + 1} ({it.get('label') or it}) points nowhere on {p}. Use page: <page id> ({', '.join(pg['id'] for pg in pages)}), anchor: <element id> ({ids or 'no elements yet'}) or link: https://... / tel:... / mailto:...; it also needs a label or icon.")
        merged = {**(m["platforms"][p].get("chrome") or {}), **raw}
        cleaned = designs._chrome(merged, pages)
        if "header" in raw and cleaned.get("header") is not None:
            cleaned["header"]["items"] = designs._chrome(raw, pages).get("header", {}).get("items", [])
        m["platforms"][p]["chrome"] = cleaned
        out.append(p)
    return f"Header/footer set on {', '.join(out)}"


def _remove_page(m, op):
    pid, out = _s(op.get("id"), 30), []
    for p in _targets(m, op, "remove_page"):
        pages = m["platforms"][p]["pages"]
        _page(m, p, pid, "remove_page")
        if len(pages) == 1:
            raise ModelError(f"{p} would have no page left.")
        m["platforms"][p]["pages"] = [x for x in pages if x["id"] != pid]
        for pg in m["platforms"][p]["pages"]:
            for e in pg["elements"]:
                if e.get("link") == f"page:{pid}":
                    e["link"] = ""
                for s in e.get("slides", []):
                    if s.get("link") == f"page:{pid}":
                        s["link"] = ""
        out.append(p)
    return f"Page {pid!r} removed from {', '.join(out)} (links to it were cleared)"


def _add_section(m, op):
    tpl, pid, out = _s(op.get("template"), 20), _s(op.get("page"), 30), []
    for p in _targets(m, op, "add_section"):
        pg = _page(m, p, pid, "add_section")
        ids = _place(pg, section(m, tpl, op, p == "windows"), "top" if op.get("at") == "top" else "end", tpl)
        out.append(f"{p}: {', '.join(ids)}")
    return f"Section {tpl!r} added to page {pid!r} ({'; '.join(out)})"


def _add_element(m, op):
    pid, raw, out = _s(op.get("page"), 30), op.get("element"), []
    if not isinstance(raw, dict) or raw.get("type") not in designs.TYPES:
        raise ModelError(f"element must be an object with a type: {', '.join(designs.TYPES)}.")
    for p in _targets(m, op, "add_element"):
        pg = _page(m, p, pid, "add_element")
        e = copy.deepcopy(raw)
        e.setdefault("x", 4)
        e.setdefault("w", 92)
        e.setdefault("h", 48)
        e["y"] = e.get("y", (_bottom(pg) + GAP) if pg["elements"] else 12)
        e["id"] = _new_id(pg, _s(e.get("id"), 30) or e["type"])
        e = _norm(e)
        pg["elements"].append(e)
        out.append(f"{p}: {e['id']}")
    return f"Element added to page {pid!r} ({'; '.join(out)})"


def _find(pg: Dict[str, Any], eid: str, name: str) -> Dict[str, Any]:
    e = next((x for x in pg["elements"] if x["id"] == eid), None)
    if not e:
        raise ModelError(f"{name}: page {pg['id']!r} has no element {eid!r} (elements: {', '.join(x['id'] for x in pg['elements']) or 'none'}).")
    return e


def _update_element(m, op):
    pid, eid, patch, out = _s(op.get("page"), 30), _s(op.get("id"), 30), op.get("set"), []
    if not isinstance(patch, dict) or not patch:
        raise ModelError("set must be an object with the properties to change, for example {\"text\": \"New\", \"style\": {\"size\": 22}}.")
    for p in _targets(m, op, "update_element"):
        e = _find(_page(m, p, pid, "update_element"), eid, "update_element")
        for k, v in patch.items():
            if k in ("id", "type"):
                continue
            e[k] = {**e.get(k, {}), **v} if k in ("style", "fields") and isinstance(v, dict) else v
        e.update(_norm(e))
        out.append(p)
    return f"Element {eid!r} on {pid!r} updated ({', '.join(out)})"


def _remove_element(m, op):
    pid, eid, out = _s(op.get("page"), 30), _s(op.get("id"), 30), []
    for p in _targets(m, op, "remove_element"):
        pg = _page(m, p, pid, "remove_element")
        _find(pg, eid, "remove_element")
        pg["elements"] = [e for e in pg["elements"] if e["id"] != eid]
        out.append(p)
    return f"Element {eid!r} removed from {pid!r} ({', '.join(out)})"


def _restack(m, op):
    """Put the elements of a page one under the other in their current order: the cure for overlaps."""
    pid, out = _s(op.get("page"), 30), []
    for p in _targets(m, op, "restack"):
        pg = _page(m, p, pid, "restack")
        flow = sorted([e for e in pg["elements"] if e["type"] not in ("coupon",) and e["z"] <= 1 and e["type"] != "box"], key=lambda e: (e["y"], e["x"]))
        y = 12
        for e in flow:
            e["y"] = y
            y += int(e["h"]) + GAP
        out.append(p)
    return f"Page {pid!r} restacked ({', '.join(out)})"


OPS = {"set_app": _set_app, "add_collection": _add_collection, "add_items": _add_items, "set_items": _set_items, "remove_collection": _remove_collection,
       "add_page": _add_page, "set_page": _set_page, "set_chrome": _set_chrome, "remove_page": _remove_page, "add_section": _add_section,
       "add_element": _add_element, "update_element": _update_element, "remove_element": _remove_element, "restack": _restack}


OPS_HELP = """Operations (ops is a list, applied all-or-nothing, in order):
 set_app {name, kind, platforms:["android","windows"], theme:{brand,bg,text,card,radius,font}}
 add_collection {name, label, title (the field that names an entry), private (true = customers can only add to it, like orders), fields:[{key,type,label,required,options}], items:[starter entries]}  (types: text, longtext, number, price, toggle, select, date, url, color, image, video, file)
 add_items / set_items {collection, items}   remove_collection {name, force}
 add_page {id, title, icon, tab (true = bottom tabs / sidebar), platform: android|windows|both (default both), sections:[...]}   set_page {id, title, icon, tab, top}   remove_page {id}
 set_chrome {platform, header:{show, title, logo, bg, color, items:[{label, icon, page|anchor|link}]}, footer:{show, style: tabs|text, text, bg, color, items:[{label, icon, page|anchor|link}]}}: the app's header and footer, the same on every page. Put only what is really needed there (at most 4 in the header, 5 in the footer). An item with anchor: <element id> scrolls to that section on its page, so Contact, About, FAQ or Offers need NO page of their own; page: opens a page; link: https://, tel:, mailto:. footer style text = a quiet line of text (and links) instead of icon tabs; show:false removes it. Without footer items the pages marked tab are the footer.
 add_section {page, template, at: end|top, platform, ...params}: sections stack themselves under each other and adapt to the platform, so you never compute positions. Templates: """ + ", ".join(TEMPLATES) + """
   hero {title, text, button, link, src, bg}; banners {slides:[{title,text,button,link,src,bg}]}; chips {items} or {collection, by} (filter chips from a select field); heading {text}; text {text}; grid {collection, cols, limit, by}; categories {collection}; cart {collection: orders} (a working cart with quantities, total and checkout; every order lands in a private Orders list in the owner's dashboard; product grids get an Add button by themselves when the list has a price field, grid/rail_grid take add: false to hide it); rail_grid {collection, by} (a left category rail that filters the product grid beside it, like a shopping app); button {label, link}; image {src, link}; video {src}; cta {title, button, link}; info {lines:[...], phone}; coupon {title, message, code, delay}; spacer {height}
 add_element {page, element:{type,...}}   update_element {page, id, set:{...}}   remove_element {page, id}   restack {page} (fixes overlaps)
 Links: "page:<id>", "https://...", "tel:+...", "app:<name>". Pictures: addresses that really load."""


# ---------------------------------------------------------------- reading it back
def summary(model: Dict[str, Any]) -> Dict[str, Any]:
    """What exists, as short lines: what the assistant reads to know where it stands (and to prove a change)."""
    pages: Dict[str, Any] = {}
    for p, v in model["platforms"].items():
        pages[p] = [{"id": pg["id"], "title": pg["title"], "tab": pg["tab"], "elements": [_line(e) for e in pg["elements"]][:60]} for pg in v["pages"]]
    return {"app": model["name"], "kind": model["kind"], "theme": {k: model["theme"][k] for k in ("brand", "bg", "text", "card", "font", "radius")},
            "lists": [{"name": c["name"], "label": c["label"], "title_field": c["title"], "fields": [f"{f['key']}:{f['type']}" for f in c["fields"]], "entries": len(c["items"])} for c in model["collections"]],
            "pages": pages, "chrome": {p: v["chrome"] for p, v in model["platforms"].items() if v.get("chrome")}}


def _line(e: Dict[str, Any]) -> str:
    t = e["type"]
    extra = {"text": lambda: repr(e.get("text", "")[:40]), "button": lambda: repr(e.get("label", "")), "banner": lambda: f"{len(e.get('slides', []))} slide(s)", "chips": lambda: ", ".join(e.get("items", [])[:4]),
             "list": lambda: f"{e.get('source', '').rsplit('/', 1)[-1][:-5]} x{e.get('limit')}, {e.get('cols')} columns", "image": lambda: "set" if e.get("src") else "no picture", "video": lambda: "set" if e.get("src") else "no video",
             "coupon": lambda: e.get("code", "")}.get(t, lambda: "")()
    return f"{e['id']} ({t}{': ' + extra if extra else ''}) y={int(e['y'])}"
