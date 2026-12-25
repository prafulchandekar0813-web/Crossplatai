"""The brief: what the assistant understood the customer wants, written down and confirmed BEFORE it builds, and checked against the finished app.

The assistant cannot see pictures, so a brief is how it stays honest about "what was asked" versus "what exists". `review` compares the brief with the app's real
state (pages, lists, texts, theme) and reports what is missing or still a placeholder; what it cannot judge it says is for the assistant to verify, never "ok".
"""
import json
import re
from typing import Any, Dict, List

FILE = "app.brief.json"
PLATFORMS = ("android", "windows")
DEFAULT_BRAND = "#3b5bdb"
PLACEHOLDERS = re.compile(r"\{brand\}|lorem ipsum|edit this banner|your text here|item \d\b|\bTODO\b", re.I)
# a promised feature -> words that mean it, and what the app must then contain
FEATURES = {
    "cart": (re.compile(r"cart|basket|order|checkout|buy|purchase", re.I), "a Cart page with a working cart and a private orders list"),
    "booking": (re.compile(r"book|appointment|reserv|schedule|slot", re.I), "a booking form or a bookings list the owner can see"),
    "contact": (re.compile(r"contact|phone|call us|address|location|hours|opening", re.I), "a page with how to reach the business"),
    "catalog": (re.compile(r"menu|catalog|product|items|services|listing|gallery", re.I), "a list the owner can edit, with entries"),
}


def _s(v: Any, n: int = 200) -> str:
    return " ".join(str(v or "").split())[:n]


ALIASES = {"what": ("what", "goal", "purpose", "description", "summary", "idea", "about"), "audience": ("audience", "users", "target", "target_users", "for"),
           "brand": ("brand", "name", "app_name", "business", "business_name"), "tone": ("tone", "feel", "mood"), "look": ("look", "style", "design", "theme"),
           "features": ("features", "must_have", "requirements", "functions", "needs"), "data": ("data", "storage"), "avoid": ("avoid", "dont", "exclude"),
           "assumptions": ("assumptions", "assumed")}


def _pick(raw: Dict[str, Any], key: str) -> Any:
    """The first non-empty value under the field's own name or a name a model naturally uses for it."""
    for k in ALIASES.get(key, (key,)):
        v = raw.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def _list(v: Any) -> List[Any]:
    if isinstance(v, str):
        return [x.strip(" -*\t") for x in re.split(r"[\n;]|,(?![^()]*\))", v) if x.strip(" -*\t")]
    return list(v) if isinstance(v, (list, tuple)) else []


def clean(raw: Any) -> Dict[str, Any]:
    """A brief with only known fields, short strings and at most twelve features. A model that names a field its own way (goal, name, must_have)
    or sends a list as one string is still understood: nothing it wrote is silently dropped."""
    raw = raw if isinstance(raw, dict) else {}
    plats = [str(p).strip().lower() for p in _list(raw.get("platforms") or raw.get("platform"))]
    conf = raw.get("confirmed")
    return {"what": _s(_pick(raw, "what"), 240), "audience": _s(_pick(raw, "audience")), "platforms": list(dict.fromkeys(p for p in plats if p in PLATFORMS)),
            "brand": _s(_pick(raw, "brand"), 60), "tone": _s(_pick(raw, "tone")), "look": _s(_pick(raw, "look"), 300),
            "features": [_s(f, 120) for f in _list(_pick(raw, "features"))[:12] if _s(f)], "data": _s(_pick(raw, "data")), "avoid": _s(_pick(raw, "avoid")),
            "assumptions": [_s(f, 160) for f in _list(_pick(raw, "assumptions"))[:8] if _s(f)],
            "confirmed": conf.strip().lower() in ("true", "yes", "y", "confirmed", "1") if isinstance(conf, str) else bool(conf)}


def gaps(b: Dict[str, Any]) -> List[str]:
    """Questions still worth asking the customer (at most four), in plain words."""
    q = []
    if not b["what"]:
        q.append("What is the app for, in one sentence?")
    if not b["platforms"]:
        q.append("Should it be for Android, Windows, or both?")
    if not b["brand"]:
        q.append("What is the business or app called?")
    if len(b["features"]) < 2:
        q.append("What are the two or three things people must be able to do in it?")
    if not b["look"] and not b["tone"]:
        q.append("What feel do you want: for example fresh and friendly, premium and dark, or simple and clean?")
    return q[:4]


def _texts(model: Dict[str, Any]) -> List[str]:
    out = [model.get("name", "")]
    for v in model["platforms"].values():
        for pg in v["pages"]:
            out.append(pg.get("title", ""))
            for e in pg["elements"]:
                out += [str(e.get(k) or "") for k in ("text", "label")] + [str(x) for x in e.get("items", []) if isinstance(x, str)]
                for s in e.get("slides", []):
                    out += [str(s.get("title") or ""), str(s.get("text") or ""), str(s.get("button") or "")]
    return out


def review(b: Dict[str, Any], model: Dict[str, Any]) -> Dict[str, Any]:
    """{problems, notes, features, verify}: problems are facts that contradict the brief; verify is what only the assistant can judge."""
    problems: List[str] = []
    notes: List[str] = []
    if not b["confirmed"]:
        problems.append("The customer has not confirmed the brief. Show it to them and save it with confirmed true only after they agree.")
    for p in b["platforms"]:
        if not model["platforms"].get(p, {}).get("pages"):
            problems.append(f"The brief asks for {p.capitalize()} but the app has no {p.capitalize()} pages.")
    texts = _texts(model)
    joined = " ".join(texts)
    if b["brand"] and b["brand"].lower() not in joined.lower():
        problems.append(f"The brand name “{b['brand']}” appears nowhere in the screens.")
    for t in texts:
        m = PLACEHOLDERS.search(t)
        if m:
            problems.append(f"A placeholder is still in the screens: “{t[:50]}”.")
            break
    empty = [c["label"] for c in model["collections"] if not c.get("private") and not c["items"]]
    if empty:
        problems.append("These lists have no starter entries, so the app opens empty: " + ", ".join(empty) + ".")
    if (b["look"] or b["tone"]) and model["theme"].get("brand", "").lower() == DEFAULT_BRAND:
        notes.append("The brand colour is still the default blue although the brief describes a look; pick colours that match it (set_app theme).")
    found = []
    private = any(c.get("private") for c in model["collections"])
    has_cart = any(e.get("name") == "cart" for v in model["platforms"].values() for pg in v["pages"] for e in pg["elements"] if e["type"] == "custom")
    has_list = any(e["type"] == "list" for v in model["platforms"].values() for pg in v["pages"] for e in pg["elements"])
    pages = " ".join(pg["title"].lower() for v in model["platforms"].values() for pg in v["pages"])
    for f in b["features"]:
        verdict, why = "check yourself", "No automatic test for this one: confirm it in app_view and app_look."
        if FEATURES["cart"][0].search(f):
            verdict, why = ("found", "A cart and a private orders list exist.") if has_cart and private else ("missing", "Needs " + FEATURES["cart"][1] + " (app_edit add_section cart).")
        elif FEATURES["catalog"][0].search(f):
            verdict, why = ("found", "A list with entries is on a screen.") if has_list and any(c["items"] for c in model["collections"]) else ("missing", "Needs " + FEATURES["catalog"][1] + ".")
        elif FEATURES["contact"][0].search(f):
            verdict, why = ("found", "A contact-like page exists.") if re.search(r"contact|visit|about|find|info|us", pages) else ("missing", "Needs " + FEATURES["contact"][1] + ".")
        elif FEATURES["booking"][0].search(f):
            verdict, why = ("found", "A booking-like page or list exists.") if re.search(r"book|appoint|reserv|schedule", pages + " " + " ".join(c["name"] for c in model["collections"])) else ("missing", "Needs " + FEATURES["booking"][1] + ".")
        found.append({"feature": f, "verdict": verdict, "why": why})
        if verdict == "missing":
            problems.append(f"Promised in the brief but not in the app: {f}. {why}")
    return {"problems": problems, "notes": notes, "features": found,
            "verify": ["Run app_look and fix every finding.", "Read the pages in app_view and compare them to the brief's features and look.",
                       "Say plainly what you could not check (you cannot see the screens as a picture)."]}


def review_handwritten(b: Dict[str, Any], files: Dict[str, bytes]) -> Dict[str, Any]:
    """For an app the assistant wrote by hand (no app.model.json): the kit's pages, lists and cart do not exist, so none of those checks apply.
    Only what can be said truthfully: is the brief confirmed, and is each promised feature even mentioned in the code."""
    problems: List[str] = []
    if not b["confirmed"]:
        problems.append("The customer has not confirmed the brief. Show it to them and save it with confirmed true only after they agree.")
    code = " ".join(d.decode("utf-8", "replace").lower() for p, d in files.items()
                    if p.lower().endswith((".py", ".js", ".ts", ".html", ".jsx", ".vue", ".json")) and "node_modules" not in p and "/venv" not in p)[:600_000]
    found = []
    for f in b["features"]:
        words = [w for w in re.findall(r"[a-z]{4,}", f.lower()) if w not in {"with", "that", "this", "from", "their", "your", "into", "them", "have", "make", "able"}]
        stems = [w[:5] for w in words]
        hit = [w for w in stems if w in code]
        if stems and not hit:
            found.append({"feature": f, "verdict": "not seen in the code", "why": "None of its words appear in the app's files. If it exists under other words, say where; if not, build it."})
            problems.append(f"Promised in the brief but nothing in the code mentions it: {f}.")
        else:
            found.append({"feature": f, "verdict": "mentioned in the code", "why": "Its words appear in the code. That is not proof it works: use it in app_look, or call its route with bash (curl)."})
    return {"problems": problems, "notes": ["This is a hand-written app, so the section-kit checks (pages per platform, lists, cart) do not apply to it. The platform wraps the web app for Android and Windows."],
            "features": found, "hand_written": True,
            "verify": ["Run app_look (it loads the app at four widths and tries the links, buttons and forms), app_data_check and check_build, and fix what they report.",
                       "Say plainly what you could not check (pages behind a login, how it looks as a picture)."]}


def dump(b: Dict[str, Any]) -> str:
    return json.dumps(b, indent=1, ensure_ascii=False) + "\n"
