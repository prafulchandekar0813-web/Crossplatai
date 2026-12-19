"""Pictures for the apps the assistant builds.

* With a key (Unsplash or Pexels, set in Admin > Pictures) the `image_search` tool returns real photos: a ready-to-use https
  address sized for a phone, a short description and the credit line the photo sites require. The address is used straight
  in the app (hotlinking is what both sites ask for).
* Without a key, or when nothing matches, it returns an `art:` picture: a drawn picture in the app's own colours with one
  symbol (render.js draws it, offline). An app therefore never shows an empty picture box.
"""
import os
import re
from typing import Any, Callable, Dict, List, Optional

import httpx

from llm_agent.config import SystemConfig

# keyword -> symbol for the drawn fallback (first match wins; checked on the lower-cased query)
SYMBOLS = [
    (("coffee", "espresso", "latte", "cappuccino", "cafe", "café"), "☕"), (("tea", "chai", "matcha"), "🍵"), (("pizza",), "🍕"), (("burger",), "🍔"),
    (("sushi", "ramen", "noodle"), "🍜"), (("cake", "pastry", "dessert", "bakery", "croissant", "cookie", "donut"), "🍰"), (("bread", "baguette"), "🥖"),
    (("ice cream", "gelato"), "🍨"), (("juice", "smoothie"), "🥤"), (("salad", "vegetable", "vegan", "organic"), "🥗"), (("fruit", "apple", "mango"), "🍎"),
    (("chicken", "biryani", "curry", "meal", "lunch", "dinner", "food", "restaurant", "menu"), "🍽"), (("beer", "wine", "cocktail", "bar"), "🍷"),
    (("salon", "hair", "barber", "haircut"), "💇"), (("spa", "massage", "wellness"), "🧖"), (("nail", "makeup", "beauty", "cosmetic", "skincare"), "💅"),
    (("gym", "fitness", "workout", "yoga", "training"), "🏋"), (("doctor", "clinic", "dental", "dentist", "health", "medical"), "🩺"),
    (("shoe", "sneaker"), "👟"), (("shirt", "dress", "fashion", "clothes", "clothing", "jacket", "saree"), "👗"), (("watch", "jewel", "ring", "necklace"), "💍"),
    (("phone", "laptop", "electronic", "gadget", "headphone"), "📱"), (("book", "library", "stationery"), "📚"), (("flower", "plant", "garden", "bouquet"), "🌸"),
    (("car", "auto", "garage", "repair"), "🚗"), (("home", "furniture", "decor", "interior", "sofa"), "🛋"), (("pet", "dog", "cat"), "🐾"),
    (("travel", "hotel", "tour", "trip", "beach"), "🏖"), (("music", "concert", "band"), "🎵"), (("photo", "camera", "studio"), "📷"),
    (("school", "course", "class", "learn", "tutor"), "🎓"), (("gift", "party", "event", "wedding"), "🎁"), (("clean", "laundry", "plumb", "electric"), "🧰"),
]
DEFAULT_SYMBOL = "✨"


def art(query: str) -> str:
    """A drawn picture for this subject: art:<symbol>:<words>."""
    q = (query or "").lower()
    sym = next((s for words, s in SYMBOLS if any(re.search(rf"\b{re.escape(w)}(?:s|es)?\b", q) for w in words)), DEFAULT_SYMBOL)
    words = re.sub(r"[^\w ]+", " ", query or "").strip()[:40] or "picture"
    return f"art:{sym}:{words}"


class Photos:
    def __init__(self, get_cfg: Callable[[], SystemConfig], client: Optional[httpx.AsyncClient] = None):
        self._cfg = get_cfg
        self._http = client or httpx.AsyncClient(timeout=httpx.Timeout(15, connect=6), follow_redirects=False, trust_env=False)

    async def aclose(self) -> None:
        await self._http.aclose()

    def _key(self) -> str:
        c = self._cfg().photos
        return c.api_key or os.environ.get("UNSPLASH_ACCESS_KEY" if c.provider == "unsplash" else "PEXELS_API_KEY", "")

    @property
    def enabled(self) -> bool:
        c = self._cfg().photos
        return c.provider in ("unsplash", "pexels") and bool(self._key())

    async def search(self, query: str, count: int = 3, orientation: str = "landscape") -> Dict[str, Any]:
        query = re.sub(r"\s+", " ", (query or "").strip())[:80]
        if not query:
            return {"status": "error", "error": "Say what the picture shows, for example 'flat white coffee' or 'barber cutting hair'."}
        count = max(1, min(int(count or 3), 6))
        fallback = {"art": art(query)}
        if not self.enabled:
            return {"status": "success", "source": "drawn", **fallback,
                    "note": "No photo service is set up (Admin > Pictures), so use this drawn picture: put the art value as the picture address (src / image). It is drawn in the app's colours and always loads."}
        try:
            photos = await (self._unsplash if self._cfg().photos.provider == "unsplash" else self._pexels)(query, count, orientation)
        except Exception as e:                                         # a failing photo service must never block the build
            return {"status": "success", "source": "drawn", **fallback, "note": f"The photo service did not answer ({type(e).__name__}); use this drawn picture instead and try image_search again later."}
        if not photos:
            return {"status": "success", "source": "drawn", **fallback, "note": f"No photo matched '{query}'. Try simpler words (one or two nouns) or use this drawn picture."}
        return {"status": "success", "source": self._cfg().photos.provider, "photos": photos, **fallback,
                "note": "Use a photo's url as the picture address. Show its credit on the app's About or footer text line ('Photos: Unsplash') when you can. art is the drawn fallback."}

    async def _unsplash(self, query: str, count: int, orientation: str) -> List[Dict[str, Any]]:
        r = await self._http.get("https://api.unsplash.com/search/photos", params={"query": query, "per_page": count, "orientation": {"square": "squarish"}.get(orientation, orientation), "content_filter": "high"},
                                 headers={"Authorization": f"Client-ID {self._key()}", "Accept-Version": "v1"})
        r.raise_for_status()
        out = []
        for p in (r.json().get("results") or [])[:count]:
            raw = (p.get("urls") or {}).get("raw") or ""
            if not raw.startswith("https://"):
                continue
            u = p.get("user") or {}
            out.append({"url": f"{raw}{'&' if '?' in raw else '?'}w=900&q=75&fit=crop&auto=format", "alt": (p.get("alt_description") or query)[:120],
                        "credit": f"Photo by {u.get('name', 'a photographer')} on Unsplash", "credit_url": (p.get("links") or {}).get("html", "")})
        return out

    async def _pexels(self, query: str, count: int, orientation: str) -> List[Dict[str, Any]]:
        r = await self._http.get("https://api.pexels.com/v1/search", params={"query": query, "per_page": count, "orientation": orientation}, headers={"Authorization": self._key()})
        r.raise_for_status()
        out = []
        for p in (r.json().get("photos") or [])[:count]:
            src = (p.get("src") or {})
            url = src.get("large") or src.get("medium") or ""
            if not url.startswith("https://"):
                continue
            out.append({"url": url, "alt": (p.get("alt") or query)[:120], "credit": f"Photo by {p.get('photographer', 'a photographer')} on Pexels", "credit_url": p.get("url", "")})
        return out
