"""Design directions for new apps, so two apps are never the same look. The model tends to copy the last reference it saw; a random pick from a
varied set, handed to it as a tool result, is what makes the next app different. Plain data plus one function."""
import random
from typing import Any, Dict, List, Optional

ARCHETYPES: List[Dict[str, Any]] = [
    {"name": "Hero first", "kinds": ["food", "shop", "service", "any"],
     "page": ["top bar: only the title", "one full-width hero banner (150 to 200 px) with a big headline and a button", "a row of 3 to 5 category chips", "a section title text", "a 2-column product list", "a small promo banner"],
     "tabs": "bottom, 4 tabs", "cards": "tall cards, big picture on top", "shape": "very rounded (20 to 28)"},
    {"name": "Category grid", "kinds": ["shop", "food", "any"],
     "page": ["top bar: location or greeting line", "a wide search-looking box (box + text), then a swipe banner of 3 offers", "a title 'Shop by category'", "a 4-column list of round-ish category cards (square, small card height)", "a title 'Popular'", "a 2-column product list"],
     "tabs": "bottom, 4 to 5 tabs with emoji icons", "cards": "square tiles, label under the picture", "shape": "rounded (14 to 18)"},
    {"name": "Editorial feed", "kinds": ["food", "service", "portfolio", "any"],
     "page": ["no top bar; a large heading text at the top (28 to 34 px, bold) with a small intro line", "one wide feature image with the caption text below it", "a 1-column list with wide cards (card height 120, picture left)", "a closing call-to-action button"],
     "tabs": "bottom, 3 tabs", "cards": "wide horizontal rows", "shape": "slightly rounded (8 to 12)"},
    {"name": "Dark premium", "kinds": ["food", "shop", "service", "any"],
     "page": ["dark theme, top bar with brand name", "a cinematic banner with one headline and one gold or neon button", "a chips row", "a 2-column list of dark cards with the price in the accent colour", "a coupon pop-up"],
     "tabs": "bottom, 4 tabs", "cards": "dark cards, accent price", "shape": "rounded (16)"},
    {"name": "Service booking", "kinds": ["service", "booking", "any"],
     "page": ["top bar with the business name", "a hero picture with the tagline text on a box", "3 service cards in a 1-column list with price and a Book button each", "a text block about the team", "a phone button 'Call us' (tel:)", "an opening-hours text block"],
     "tabs": "bottom, 4 tabs: Home, Services, Book, Contact", "cards": "wide cards with a button", "shape": "rounded (12 to 16)"},
    {"name": "Bold poster", "kinds": ["food", "shop", "portfolio", "any"],
     "page": ["huge headline text (36 to 44 px, weight 800) over a colourful box block", "a short line of text", "one big button", "a swipe banner of 3 colourful slides with no pictures (solid colours, big words)", "a 2-column list"],
     "tabs": "bottom, 3 tabs", "cards": "colourful flat cards, no shadow", "shape": "sharp or pill (0 or 30)"},
    {"name": "Magazine rows", "kinds": ["food", "shop", "any"],
     "page": ["top bar with title", "chips row", "section title 'Today' then a 1-column list with large pictures (card height 220)", "a text block with a story", "section title 'More' then a 2-column list"],
     "tabs": "bottom, 4 tabs", "cards": "large photo cards", "shape": "rounded (10)"},
    {"name": "Compact catalogue", "kinds": ["shop", "any"],
     "page": ["top bar with the shop name", "a slim promo banner (90 px)", "chips row of categories", "a 3-column list of small cards (card height 150)", "a button 'See everything'"],
     "tabs": "bottom, 4 tabs", "cards": "small dense cards", "shape": "rounded (12)"},
]
PALETTES: List[Dict[str, Any]] = [
    {"name": "Tomato and cream", "brand": "#e23744", "bg": "#fff8f4", "text": "#2b1b17", "card": "#ffffff", "font": "rounded"},
    {"name": "Forest and sand", "brand": "#2f6f4f", "bg": "#f6f3ea", "text": "#1d2a22", "card": "#fffdf7", "font": "serif"},
    {"name": "Ocean ink", "brand": "#1b6ec2", "bg": "#f1f6fb", "text": "#0f2336", "card": "#ffffff", "font": "system"},
    {"name": "Night gold", "brand": "#e0b04a", "bg": "#121212", "text": "#f4efe6", "card": "#1d1d1d", "font": "serif"},
    {"name": "Berry", "brand": "#a4226f", "bg": "#fdf2f8", "text": "#2a1022", "card": "#ffffff", "font": "rounded"},
    {"name": "Citrus", "brand": "#f08c00", "bg": "#fffbea", "text": "#2f2410", "card": "#ffffff", "font": "rounded"},
    {"name": "Slate and mint", "brand": "#12a594", "bg": "#eef2f4", "text": "#17252d", "card": "#ffffff", "font": "system"},
    {"name": "Plum night", "brand": "#9d7bff", "bg": "#14101f", "text": "#efeafc", "card": "#201a31", "font": "system"},
    {"name": "Terracotta", "brand": "#c4572b", "bg": "#faf1ea", "text": "#33211a", "card": "#fffaf6", "font": "serif"},
    {"name": "Clean mono", "brand": "#111111", "bg": "#ffffff", "text": "#111111", "card": "#f4f4f5", "font": "mono"},
]


def direction(kind: str = "", seed: Optional[int] = None) -> Dict[str, Any]:
    rnd = random.Random(seed)
    k = (kind or "any").lower()
    pool = [a for a in ARCHETYPES if any(x in k or k in x for x in a["kinds"])] or ARCHETYPES
    a, p = rnd.choice(pool), rnd.choice(PALETTES)
    return {"layout": a, "palette": p, "radius": int(rnd.choice([8, 12, 16, 20, 24])),
            "how_to_use": ("Build the pages from this layout and palette (theme brand, bg, text, card, font, radius). Adapt it to the app: real names, real texts, the app's own pictures. "
                           "Do NOT copy a reference screenshot: a reference shows the QUALITY to reach (clear hierarchy, fixed bars, swipe banners, product cards), never the look. "
                           "Give the other platform its own layout: Android is one column with bottom tabs; Windows uses the width (sidebar tabs, 2 to 4 columns, larger banner).")}
