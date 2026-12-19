"""What the platform will actually show for a project, worked out BEFORE the assistant says it is done.

The assistant cannot see the deployed app, so it used to claim "added the page" or "fixed the products" without anything changing. This reads the
project files the way the platform will on Update (admin.json -> dashboard, content.seed.json -> starter content, ui.<platform>.json -> design) and
returns concrete problems with the fix in the sentence, plus `will_show`: the plain list of what the owner will see. Pure function over {path: bytes}.
"""
import json
import re
from typing import Any, Dict, List

from llm_agent import admin_kit, content, designs

SOURCE_FILES = (".html", ".htm", ".js", ".mjs", ".jsx", ".ts", ".tsx", ".py", ".vue", ".svelte")
DEFAULT_BRAND = "#3b5bdb"


def _json(files: Dict[str, bytes], name: str):
    raw = files.get(name)
    if raw is None:
        return None, ""
    try:
        return json.loads(raw.decode("utf-8", "replace")), ""
    except ValueError as e:
        return None, f"{name} is not valid JSON ({e}). Fix the syntax: nothing in it is used until it parses."


def _lum(h: str) -> float:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a: str, b: str) -> float:
    x, y = sorted((_lum(a), _lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def _admin(files: Dict[str, bytes], problems: List[str], warnings: List[str], code: str) -> Dict[str, Any]:
    raw, err = _json(files, "admin.json")
    if err:
        problems.append(err)
        return {}
    if raw is None:
        return {}
    schema = admin_kit.parse(files["admin.json"])
    cols = raw.get("collections") if isinstance(raw, dict) else None
    if not isinstance(cols, list) or not cols:
        if isinstance(raw, dict) and "paths" in raw and "collections" not in raw:
            return {}                                                    # the older admin.json that only lists the app's own admin paths
        problems.append('admin.json has no "collections" list, so Open admin has nothing to show. Write {"title": "...", "collections": [{"name": "dishes", "fields": [...]}]}.')
        return {}
    kept = {c["name"]: c for c in schema.get("collections", [])}
    for c in cols[:admin_kit.MAX_COLLECTIONS + 5]:
        name = str(c.get("name", "")) if isinstance(c, dict) else ""
        if name not in kept:
            why = "the name must be lowercase letters, numbers, - or _ (for example dishes)" if not admin_kit.NAME.fullmatch(name) else "it has no valid field or repeats another collection"
            problems.append(f"The collection {name!r} in admin.json is IGNORED, so it will not appear in the dashboard: {why}.")
            continue
        have = {f["key"] for f in kept[name]["fields"]}
        for f in (c.get("fields") or []):
            key = str(f.get("key", "")) if isinstance(f, dict) else ""
            if key not in have:
                problems.append(f"The field {key!r} of {name!r} in admin.json is IGNORED (the key must be lowercase letters, numbers, - or _; the type one of: {', '.join(admin_kit.TYPES)}).")
    for name, c in kept.items():
        if c.get("store") != "platform":
            if "admin-api" not in code:
                problems.append(f"{name!r} is kept by the app (no \"store\": \"platform\") but the app has no /admin-api routes, so the dashboard shows an error for it. "
                                f"Either set \"store\": \"platform\" (best for content the owner edits) or write GET/POST /admin-api/{name} and PUT/DELETE /admin-api/{name}/<id>.")
    return schema


def _seed(files: Dict[str, bytes], schema: Dict[str, Any], problems: List[str], warnings: List[str]) -> Dict[str, int]:
    platform = [c for c in schema.get("collections", []) if c.get("store") == "platform" and not c.get("private")]      # private lists (orders) are filled by customers
    data, err = _json(files, "content.seed.json")
    if err:
        problems.append(err)
        data = None
    counts: Dict[str, int] = {}
    if not platform:
        return counts
    if not isinstance(data, dict):
        if not err:
            problems.append("There is no content.seed.json, so the app opens EMPTY and the owner has nothing to edit. Write it: {\"" + platform[0]["name"] + "\": [12 to 20 realistic entries]}.")
        return counts
    for key in data:
        if key not in {c["name"] for c in platform}:
            problems.append(f"content.seed.json has {key!r} but admin.json has no collection with \"store\": \"platform\" of that name, so those entries are never loaded.")
    for c in platform:
        rows = data.get(c["name"])
        if not isinstance(rows, list) or not rows:
            problems.append(f"content.seed.json has no starter entries for {c['name']!r}: it will open empty. Add 12 to 20 realistic entries.")
            continue
        ok, bad, with_pic = 0, [], 0
        pic = next((f["key"] for f in c["fields"] if f["type"] in ("image", "video")), "")
        for i, r in enumerate(rows[:200]):
            try:
                item = content.clean_item(c, r, lenient=True)
                ok += 1
                with_pic += bool(pic and item.get(pic))
            except ValueError as e:
                bad.append(f"#{i + 1}: {e}")
        counts[c["name"]] = ok
        if bad:
            problems.append(f"{len(bad)} starter entries of {c['name']!r} are rejected ({'; '.join(bad[:3])}). The title field is {c['title']!r}: every entry needs it.")
        if 0 < ok < 8:
            warnings.append(f"Only {ok} starter entries for {c['name']!r}; aim for 12 to 20 so the app looks alive.")
        if pic and ok and with_pic < ok // 2:
            warnings.append(f"Most starter entries of {c['name']!r} have no {pic!r} picture, so the app will look bare. Add pictures that really load.")
    return counts


def _walk_elements(design: Dict[str, Any]):
    for p in design.get("pages", []):
        for e in p.get("elements", []):
            yield p, e


def _design(platform: str, raw: Any, files: Dict[str, bytes], schema: Dict[str, Any], problems: List[str], warnings: List[str], notes: List[str], code: str = "") -> Dict[str, Any]:
    clean = designs.clean(raw)
    label = platform.capitalize()
    if not clean:
        problems.append(f"ui.{platform}.json has no valid page, so {label} users will see nothing. It needs {{\"pages\": [{{\"id\": \"home\", \"title\": \"Home\", \"elements\": [...]}}]}}.")
        return {}
    rawpages = raw.get("pages", []) if isinstance(raw, dict) else []
    kept = {p["id"] for p in clean["pages"]}
    for rp in rawpages:
        pid = str(rp.get("id", "")) if isinstance(rp, dict) else ""
        if pid not in kept:
            problems.append(f"A page of ui.{platform}.json is IGNORED ({pid!r}): its id must be lowercase letters, numbers, - or _ and unique, and at most {designs.MAX_PAGES} pages are kept.")
            continue
        for i, re_ in enumerate(rp.get("elements", [])):
            t = re_.get("type") if isinstance(re_, dict) else None
            if t not in designs.TYPES:
                problems.append(f"An element of page {pid!r} in ui.{platform}.json is IGNORED: type {t!r} is not one of {', '.join(designs.TYPES)}.")
    cols = {c["name"]: c for c in schema.get("collections", []) if c.get("store") == "platform"}
    ids = {p["id"] for p in clean["pages"]}
    raw_by_id = {str(p.get("id")): p for p in rawpages if isinstance(p, dict)}
    for page in clean["pages"]:
        raw_els = {str(x.get("id")): x for x in raw_by_id.get(page["id"], {}).get("elements", []) if isinstance(x, dict)}
        for e in page["elements"]:
            r = raw_els.get(e["id"], {})
            for key in ("src", "link"):
                if r.get(key) and not e.get(key):
                    problems.append(f"{e['id']!r} on page {page['id']!r} ({platform}): the {key} {str(r[key])[:50]!r} is refused (use https://..., a /path, page:<id>, app:<name>, tel:+...), so it is blank.")
            for link in [e.get("link", "")] + [s.get("link", "") for s in e.get("slides", [])]:
                if link.startswith("page:") and link[5:] not in ids:
                    problems.append(f"{e['id']!r} on page {page['id']!r} ({platform}) opens the page {link[5:]!r}, which does not exist in ui.{platform}.json. Add the page or fix the link.")
            for ev in e.get("events", []):
                for act in ev["do"]:
                    if act["act"] == "call" and act.get("handler") and not re.search(r"handlers(\.|\[[\"'])" + re.escape(act["handler"]) + r"\b", code):
                        problems.append(f"{e['id']!r} on page {page['id']!r} ({platform}) runs the app code {act['handler']!r}, but no WB.handlers.{act['handler']} exists in the app's code. Write it or change the step.")
            if e["type"] == "list":
                src = e.get("source", "")
                if r.get("source") and not src:
                    problems.append(f"The list {e['id']!r} on page {page['id']!r} ({platform}) has a refused source {str(r['source'])[:50]!r}: use /__wb/content/<collection>.json.")
                m = re.fullmatch(r"/__wb/content/([a-z0-9_-]+)\.json", src)
                if m and m.group(1) not in cols:
                    problems.append(f"The list {e['id']!r} on page {page['id']!r} ({platform}) reads {src}, but admin.json has no collection {m.group(1)!r} with \"store\": \"platform\". It would stay empty.")
                elif m:
                    keys = {f["key"] for f in cols[m.group(1)]["fields"]}
                    for fk, fv in (e.get("fields") or {}).items():
                        if fv and fv not in keys:
                            problems.append(f"The list {e['id']!r} ({platform}) shows the {fk} from the field {fv!r}, but {m.group(1)!r} has no such field (it has: {', '.join(sorted(keys))}).")
                elif src and src.split("?")[0] not in code and not src.startswith("/live/"):
                    problems.append(f"The list {e['id']!r} on page {page['id']!r} ({platform}) reads {src}, but no code of the app answers that route, so it stays empty. "
                                    "Add the route (a backend route or an adapter returning {\"items\": [...]}) or point the list at /__wb/content/<collection>.json.")
                elif src:
                    warnings.append(f"The list {e['id']!r} ({platform}) reads {src}, a route of the app itself: make sure the app answers it publicly with {{\"items\": [...]}} or an array. Content the owner edits should use /__wb/content/<name>.json.")
    tabs = [p for p in clean["pages"] if p["tab"]]
    if not tabs and len(clean["pages"]) > 1:
        warnings.append(f"No page of {platform} has \"tab\": true, so users cannot move between the {len(clean['pages'])} pages. Mark the main 3 to 5 pages as tabs.")
    if platform == "android" and len(tabs) > 5:
        warnings.append(f"Android shows {len(tabs)} tabs; keep 3 to 5 so they stay tappable.")
    # design notes (the look of the data, since there is no HTML to judge)
    th = clean["theme"]
    if contrast(th["text"], th["bg"]) < 4.5:
        notes.append(f"{label}: the text colour {th['text']} on the background {th['bg']} is hard to read (contrast {contrast(th['text'], th['bg']):.1f}, aim for 4.5 or more).")
    first = clean["pages"][0]
    if not any(e["type"] in ("banner", "image", "video") for e in first["elements"]):
        notes.append(f"{label}: the first page has no banner, picture or video, so it opens plain. Lead with a hero banner or a picture.")
    if sum(1 for _, e in _walk_elements(clean) if e["type"] in ("image", "banner") and not (e.get("src") or any(s.get("src") for s in e.get("slides", [])))) > 2:
        notes.append(f"{label}: several pictures and banners have no picture address, so they show grey boxes. Use addresses that load, or use banner colours and text deliberately.")
    for page in clean["pages"]:
        if not page["elements"]:
            notes.append(f"{label}: the page {page['id']!r} is empty. Give it content or remove it.")
        flow = [e for e in page["elements"] if e["type"] not in ("box", "coupon")]
        for i, a in enumerate(flow):
            for b in flow[i + 1:]:
                ox = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
                oy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
                if ox > 0 and oy > 0 and ox * oy > 0.25 * min(a["w"] * a["h"], b["w"] * b["h"]):
                    notes.append(f"{label}: on {page['id']!r} the elements {a['id']!r} and {b['id']!r} overlap. Move one down (y is pixels from the top, h is its height).")
                    break
        if any(e["type"] == "text" and e["style"].get("size", 16) < 12 for e in page["elements"]):
            notes.append(f"{label}: some text on {page['id']!r} is below 12px and hard to read.")
    return clean


def check(files: Dict[str, bytes]) -> Dict[str, Any]:
    has_ui = {p: f"ui.{p}.json" in files for p in designs.PLATFORMS}
    if not any(has_ui.values()) and "admin.json" not in files:
        return {"applies": False, "problems": [], "warnings": [], "design": [], "will_show": {}}
    problems: List[str] = []
    warnings: List[str] = []
    notes: List[str] = []
    code = "\n".join(b.decode("utf-8", "replace") for n, b in files.items() if n.endswith(SOURCE_FILES) and len(b) < 400_000)
    schema = _admin(files, problems, warnings, code)
    seed = _seed(files, schema, problems, warnings)
    cleaned: Dict[str, Dict[str, Any]] = {}
    for p in designs.PLATFORMS:
        if has_ui[p]:
            raw, err = _json(files, f"ui.{p}.json")
            if err:
                problems.append(err)
            elif raw is not None:
                cleaned[p] = _design(p, raw, files, schema, problems, warnings, notes, code)
    if cleaned:
        html = files.get("index.html", b"").decode("utf-8", "replace") or next((b.decode("utf-8", "replace") for n, b in files.items() if n.endswith("index.html")), "")
        if "__wb/render.js" not in html:
            problems.append("index.html does not load the design renderer, so the owner's design never shows. It must contain <div id=\"wb-app\"></div><script src=\"__wb/render.js\"></script> (relative, no leading slash).")
        if re.search(r"""["']/__wb/""", html):
            problems.append("index.html uses \"/__wb/...\" (leading slash). Use \"__wb/render.js\" so it also works when the app is served under /live/<id>/.")
        missing = [h for h in set(re.findall(r"""link"\s*:\s*"app:([A-Za-z0-9_-]+)""", json.dumps([files[f"ui.{p}.json"].decode("utf-8", "replace") for p in cleaned]))) if f"handlers.{h}" not in code and f"handlers[\"{h}\"]" not in code]
        for h in missing:
            warnings.append(f"A button calls the app action {h!r} but no WB.handlers.{h} is defined in the app's scripts, so tapping it does nothing.")
        for w in designs.warnings(cleaned):
            warnings.append(w + " (Create the same page in the other file, or accept that the app differs per platform.)")
    for c in schema.get("collections", []):
        if c.get("store") == "platform" and not c.get("private"):
            name = c["name"]
            used = f"__wb/content/{name}.json" in code or any(f"/__wb/content/{name}.json" in json.dumps(d) for d in cleaned.values())
            if not used:
                problems.append(f"Nothing in the app reads {name!r} from the platform, so what the owner adds or edits will NOT show. Read it from __wb/content/{name}.json "
                                f"(a design list uses source \"/__wb/content/{name}.json\"), never from a hard-coded list or the app's own database.")
    will = {"dashboard": [f"{c['label']} ({len(c['fields'])} fields, kept by {'the platform' if c.get('store') == 'platform' else 'the app'})" for c in schema.get("collections", [])],
            "starter_entries": seed, "pages": {p: [f"{x['title']}{' (tab)' if x['tab'] else ''}" for x in d["pages"]] for p, d in cleaned.items()},
            "when": "Nothing changes in the deployed app until the owner presses Update in Manage app. The screens then go live with that Update and show in Preview; "
                    "new lists appear in Edit app and the owner's saves there are live at once (or after Publish when the owner turned review on)."}
    return {"applies": True, "problems": problems, "warnings": warnings, "design": notes, "will_show": will}
