"""Three built-in designs (shop, food, booking) for each platform, so the library is useful from the first day.

They are built with the same sections the assistant and the Designer use, then given events (what happens on tap, on page open, after a few seconds).
Managers can duplicate them and change the copy; only the administrator edits the originals. Texts use {brand}, which the assistant replaces with the customer's name.
"""
from typing import Any, Dict, List, Tuple

from llm_agent import app_model, design_library

KINDS: Dict[str, Dict[str, Any]] = {
    "shop": {"name": "Fresh shop", "color": "#2b8a3e", "note": "Grocery, retail and any shop that sells products with categories and a cart."},
    "food": {"name": "Food and drinks", "color": "#e8590c", "note": "Restaurants, cafes, bakeries and delivery: a menu with specials, a cart, opening hours and contact."},
    "booking": {"name": "Book a service", "color": "#4263eb", "note": "Salons, clinics, repairs, classes and other businesses where people book or enquire instead of buying."},
}


def _go(page: str) -> List[Dict[str, Any]]:
    return [{"on": "tap", "do": [{"act": "go", "page": page}]}]


def _pages(kind: str, wide: bool) -> List[Dict[str, Any]]:
    """The page operations of one design: (id, title, icon, sections)."""
    hero = {"template": "hero", "title": "Welcome to {brand}", "text": {"shop": "Fresh every day, delivered to you", "food": "Made fresh, served with care", "booking": "Book your visit in a minute"}[kind],
            "button": {"shop": "Shop now", "food": "See the menu", "booking": "Book now"}[kind], "link": "page:shop" if kind != "booking" else "page:book"}
    info = {"template": "info", "lines": ["Open every day, 9 am to 9 pm", "Your address here", "Questions? Call us"], "phone": "+910000000000"}
    if kind == "shop":
        home = [hero, {"template": "heading", "text": "Shop by category"}, {"template": "categories", "collection": "categories"}, {"template": "heading", "text": "Popular today"}, {"template": "grid", "collection": "products", "limit": 6}, {"template": "coupon", "title": "Welcome gift", "message": "Use this code on your first order", "code": "WELCOME10", "delay": 4}]
        shop = [{"template": "chips", "collection": "products", "by": "category"}, {"template": "grid", "collection": "products", "by": "category", "limit": 12}] if not wide else [{"template": "rail_grid", "collection": "products", "by": "category", "limit": 12}]
        return [("home", "Home", "🏠", True, home), ("shop", "Shop", "🛍", True, shop), ("cart", "Cart", "🛒", True, [{"template": "cart"}]), ("contact", "Contact", "☎", True, [{"template": "heading", "text": "Find us"}, info])]
    if kind == "food":
        home = [hero, {"template": "heading", "text": "Today's specials"}, {"template": "grid", "collection": "products", "limit": 4, "cols": 2}, {"template": "cta", "title": "Hungry? Order in a minute", "button": "Order now", "link": "page:shop"}]
        menu = [{"template": "chips", "collection": "products", "by": "category"}, {"template": "grid", "collection": "products", "by": "category", "limit": 12}] if not wide else [{"template": "rail_grid", "collection": "products", "by": "category", "limit": 12}]
        return [("home", "Home", "🍽", True, home), ("shop", "Menu", "📋", True, menu), ("cart", "Cart", "🛒", True, [{"template": "cart"}]), ("contact", "Visit", "📍", True, [{"template": "heading", "text": "Visit us"}, info, {"template": "coupon", "title": "Free dessert", "message": "Show this code with your order", "code": "SWEET", "delay": 6}])]
    home = [hero, {"template": "heading", "text": "Our services"}, {"template": "grid", "collection": "products", "limit": 6, "cols": 1 if not wide else 3, "card_height": 110 if not wide else 220, "add": False},
            {"template": "cta", "title": "Not sure which? Talk to us", "button": "Call now", "link": "tel:+910000000000"}]
    book = [{"template": "heading", "text": "Book your visit"}, {"template": "text", "text": "Choose a service, then call or message us with your preferred day and time. We confirm every booking personally."},
            {"template": "chips", "collection": "products", "by": "category"}, {"template": "grid", "collection": "products", "by": "category", "limit": 6, "cols": 1 if not wide else 3, "card_height": 110 if not wide else 220, "add": False},
            {"template": "button", "label": "Call to book", "link": "tel:+910000000000"}]
    return [("home", "Home", "🏠", True, home), ("book", "Book", "📅", True, book), ("contact", "About", "ℹ", True, [{"template": "heading", "text": "About {brand}"}, {"template": "text", "text": "Tell customers who you are, how long you have been doing this and what makes you different."}, info])]


def build(kind: str, platform: str) -> Dict[str, Any]:
    """The design (theme and pages with events) for a kind on a platform."""
    meta, wide = KINDS[kind], platform == "windows"
    model = app_model.new()
    model["name"], model["theme"]["brand"] = "{brand}", meta["color"]
    model["collections"] = [{**c, "items": design_library.sample_items(c["name"])} for c in design_library.SCHEMA]
    model["platforms"] = {platform: {"pages": []}}
    ops: List[Dict[str, Any]] = [{"op": "add_page", "id": pid, "title": title, "icon": icon, "tab": tab, "platform": platform, "sections": sections} for pid, title, icon, tab, sections in _pages(kind, wide)]
    new, _ = app_model.apply(model, ops)
    design = {"theme": new["theme"], "pages": new["platforms"][platform]["pages"]}
    first = design["pages"][0]
    for p in design["pages"]:
        p["top"]["title"] = "{brand}" if p is first else p["title"]
        for e in p["elements"]:
            if e["type"] == "banner":                                    # the hero's button goes where the Manager says, here through an event rather than a link
                dest = (e["slides"][0].get("link") or "")[5:]
                if dest:
                    e["slides"][0]["link"] = ""
                    e["events"] = _go(dest)
    if kind == "booking":                                                # a friendly nudge after a few seconds
        first["events"] = [{"on": "timer", "after": 8, "do": [{"act": "popup", "title": "First visit? Ask about our welcome offer", "text": "Call us and mention this message", "button": "OK"}]}]
    else:
        first["events"] = [{"on": "open", "do": [{"act": "toast", "text": "Welcome to {brand}"}]}]
    return design


def all_defaults() -> List[Tuple[str, str, Dict[str, Any]]]:
    """[(key, name, design)] for every kind and platform; the key ('shop-android') identifies a built-in design for good."""
    out = []
    for kind, meta in KINDS.items():
        for platform in ("android", "windows"):
            out.append((f"{kind}-{platform}", f"{meta['name']} ({platform.capitalize()})", build(kind, platform)))
    return out
