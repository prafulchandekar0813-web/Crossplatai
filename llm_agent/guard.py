"""Who is trying what: real visitor address, security log, blocked addresses, approximate location.

* `client_ip` reads the visitor's address behind the hosting platform's proxy. It counts from the RIGHT of
  X-Forwarded-For (the proxy appends the real address there); anything the visitor wrote on the left is ignored,
  so nobody can pretend to be another address to dodge a limit or poison the log.
* Events are kept 30 days, grouped per address in the admin "Security" tab.
* Location: an address gives a country, region and city at best, with the coordinates of that city's middle. It is
  approximate (mobile networks, VPNs and company networks show the provider's place). It comes from an offline
  MaxMind GeoLite2-City file when one is installed (GEOIP_DB or data/GeoLite2-City.mmdb); nothing leaves the server.
"""
import asyncio
import ipaddress
import os
import time
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

RETENTION_DAYS = 30
MAX_DETAIL = 300
MAX_ROWS_PER_IP = 500
AUTO_BAN_FAILURES = 25          # failed sign-ins from one address (any usernames) inside the window ...
AUTO_BAN_WINDOW = 600           # ... ten minutes
AUTO_BAN_SECONDS = 3600         # ... block it for an hour

KINDS = {
    "login_failed": "Wrong password for a user",
    "admin_login_failed": "Wrong password for the admin account",
    "admin_denied": "Tried the admin area without being the admin",
    "app_password_failed": "Wrong app id or password in Manage app",
    "private_data_denied": "Asked for a private list (orders) of an app",
    "path_escape": "Tried to read outside its own folder",
    "register_flood": "Created too many accounts",
    "auto_blocked": "Blocked automatically after too many failures",
    "blocked_request": "Request refused: this address is blocked",
}


def parse_ip(value: str) -> Optional[str]:
    try:
        return str(ipaddress.ip_address((value or "").strip().strip("[]")))
    except ValueError:
        return None


def client_ip(headers, peer: str = "", hops: int = 0) -> str:
    """The visitor's address. hops = how many trusted proxies sit in front of the app (Render: 1, local: 0)."""
    if hops > 0:
        parts = [p.strip() for p in (headers.get("x-forwarded-for") or "").split(",") if p.strip()]
        if len(parts) >= hops:
            ip = parse_ip(parts[-hops])
            if ip:
                return ip
    return parse_ip(peer) or "unknown"


def trusted_hops() -> int:
    raw = os.environ.get("TRUSTED_PROXY_HOPS")
    if raw is not None and raw.strip().isdigit():
        return min(5, int(raw))
    return 1 if os.environ.get("PORT") else 0


class Geo:
    """Approximate location of an address from an offline GeoLite2-City file. Unavailable = says so, never guesses."""

    def __init__(self, path: str = "", reader=None):
        self.path, self._reader, self.note = path, reader, ""
        if reader is None:
            self._open()

    def _open(self) -> None:
        for cand in [self.path, os.environ.get("GEOIP_DB", ""), "data/GeoLite2-City.mmdb"]:
            if cand and Path(cand).is_file():
                try:
                    import maxminddb
                    self._reader = maxminddb.open_database(cand)
                    self.path = cand
                    return
                except Exception as e:                       # missing package or a damaged file
                    self.note = f"Location file found but could not be read ({type(e).__name__})."
                    return
        self.note = "No location database installed. Add GeoLite2-City.mmdb (free from MaxMind) as data/GeoLite2-City.mmdb or set GEOIP_DB."

    @property
    def available(self) -> bool:
        return self._reader is not None

    def lookup(self, ip: str) -> Dict[str, Any]:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return {"place": "unknown address"}
        if a.is_private or a.is_loopback or a.is_link_local:
            return {"place": "local or private network"}
        if self._reader is None:
            return {"place": "location not available", "note": self.note}
        try:
            r = self._reader.get(ip) or {}
        except Exception:
            return {"place": "not found in the location database"}
        name = lambda d: ((d or {}).get("names") or {}).get("en", "")          # noqa: E731
        loc = r.get("location") or {}
        sub = (r.get("subdivisions") or [{}])[0]
        place = ", ".join(x for x in (name(r.get("city")), name(sub), name(r.get("country"))) if x) or "not found in the location database"
        out: Dict[str, Any] = {"place": place, "country": (r.get("country") or {}).get("iso_code", "")}
        if loc.get("latitude") is not None and loc.get("longitude") is not None:
            out.update({"latitude": round(float(loc["latitude"]), 4), "longitude": round(float(loc["longitude"]), 4),
                        "accuracy_km": loc.get("accuracy_radius"), "approximate": True})
        return out


class Guard:
    def __init__(self, db, hops: Optional[int] = None, geo: Optional[Geo] = None):
        self.db = db
        self.hops = trusted_hops() if hops is None else hops
        self.geo = geo or Geo()
        self._blocked: Dict[str, float] = {}                         # ip -> until (0 = until unblocked)
        self._fails: Dict[str, Deque[float]] = defaultdict(deque)
        self._regs: Dict[str, Deque[float]] = defaultdict(deque)
        self._loaded = False
        self._geo_cache = lru_cache(maxsize=512)(self.geo.lookup)

    def ip(self, request) -> str:
        return client_ip(request.headers, request.client.host if request.client else "", self.hops)

    # ---- blocking ---------------------------------------------------------------------------------
    async def load(self) -> None:
        now = time.time()
        rows = await self.db.fetchall("SELECT ip, until FROM blocked_ips")
        self._blocked = {r["ip"]: r["until"] for r in rows if not r["until"] or r["until"] > now}
        self._loaded = True

    def is_blocked(self, ip: str) -> bool:
        until = self._blocked.get(ip)
        if until is None:
            return False
        if until and until < time.time():
            self._blocked.pop(ip, None)
            return False
        return True

    async def block(self, ip: str, reason: str = "", hours: float = 0, auto: bool = False) -> None:
        until = time.time() + hours * 3600 if hours else 0
        self._blocked[ip] = until
        await self.db.execute("INSERT OR REPLACE INTO blocked_ips (ip, reason, until, auto, created_at) VALUES (?,?,?,?,?)",
                              (ip, (reason or "")[:200], until, 1 if auto else 0, time.time()))

    async def unblock(self, ip: str) -> bool:
        self._blocked.pop(ip, None)
        self._fails.pop(ip, None)
        return await self.db.execute("DELETE FROM blocked_ips WHERE ip=?", (ip,)) > 0

    async def blocked_list(self) -> List[Dict[str, Any]]:
        now = time.time()
        rows = await self.db.fetchall("SELECT ip, reason, until, auto, created_at FROM blocked_ips ORDER BY created_at DESC")
        return [{**dict(r), "location": self._geo_cache(r["ip"]).get("place", "")} for r in rows if not r["until"] or r["until"] > now]

    # ---- recording ---------------------------------------------------------------------------------
    async def record(self, ip: str, kind: str, detail: str = "", user: str = "", path: str = "") -> None:
        """Best effort: a failure here never breaks the request being refused."""
        if kind not in KINDS or not ip:
            return
        try:
            await self.db.insert("INSERT INTO security_events (ip, kind, detail, user_id, path, created_at) VALUES (?,?,?,?,?,?)",
                                 (ip, kind, (detail or "")[:MAX_DETAIL], (user or "")[:64], (path or "")[:160], time.time()))
            if kind in ("login_failed", "admin_login_failed", "app_password_failed"):
                q = self._fails[ip]
                now = time.monotonic()
                q.append(now)
                while q and q[0] < now - AUTO_BAN_WINDOW:
                    q.popleft()
                if len(q) >= AUTO_BAN_FAILURES and not self.is_blocked(ip):
                    await self.block(ip, f"{len(q)} failed sign-ins in {AUTO_BAN_WINDOW // 60} minutes", AUTO_BAN_SECONDS / 3600, auto=True)
                    await self.record(ip, "auto_blocked", f"{len(q)} failed sign-ins in {AUTO_BAN_WINDOW // 60} minutes; blocked for {AUTO_BAN_SECONDS // 3600} hour")
        except Exception:
            pass

    def too_many_accounts(self, ip: str, limit: int = 20, window: int = 3600) -> bool:
        """Registration flood guard: counts attempts, successful or not."""
        q = self._regs[ip]
        now = time.monotonic()
        while q and q[0] < now - window:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        return False

    # ---- reading -----------------------------------------------------------------------------------
    async def report(self, hours: int = 72, limit: int = 300) -> Dict[str, Any]:
        since = time.time() - max(1, min(hours, 24 * RETENTION_DAYS)) * 3600
        rows = await self.db.fetchall(
            "SELECT id, ip, kind, detail, user_id, path, created_at FROM security_events WHERE created_at >= ? ORDER BY id DESC LIMIT 5000", (since,))
        groups: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            g = groups.setdefault(r["ip"], {"ip": r["ip"], "count": 0, "kinds": {}, "users": set(), "paths": set(), "first": r["created_at"], "last": r["created_at"]})
            g["count"] += 1
            g["kinds"][r["kind"]] = g["kinds"].get(r["kind"], 0) + 1
            if r["user_id"]:
                g["users"].add(r["user_id"])
            if r["path"]:
                g["paths"].add(r["path"])
            g["first"], g["last"] = min(g["first"], r["created_at"]), max(g["last"], r["created_at"])
        out = []
        for g in sorted(groups.values(), key=lambda x: (-x["count"], -x["last"])):
            out.append({**g, "users": sorted(g["users"])[:10], "paths": sorted(g["paths"])[:10], "blocked": self.is_blocked(g["ip"]),
                        "location": self._geo_cache(g["ip"])})
        return {"hours": hours, "groups": out[:200], "events": [dict(r) for r in rows[:limit]], "blocked": await self.blocked_list(),
                "kinds": KINDS, "geo_available": self.geo.available, "geo_note": self.geo.note, "proxy_hops": self.hops,
                "note": "Locations are approximate: an address shows the provider's city at best, never a street or a person. VPNs and mobile networks show somewhere else."}

    async def purge(self) -> int:
        cutoff = time.time() - RETENTION_DAYS * 86400
        n = await self.db.execute("DELETE FROM security_events WHERE created_at < ?", (cutoff,))
        n += await self.db.execute("DELETE FROM blocked_ips WHERE until > 0 AND until < ?", (time.time(),))
        await self.db.execute(
            "DELETE FROM security_events WHERE id IN (SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY ip ORDER BY id DESC) AS rn FROM security_events) WHERE rn > ?)",
            (MAX_ROWS_PER_IP,))
        return n

    def log_task(self, coro) -> None:
        try:
            asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            pass
