"""Content the PLATFORM keeps for an app (collections with "store": "platform" in admin.json): dishes, banners, texts, anything the owner edits.

Why the platform and not the app: the owner's edits and the starter content must reach the customer screens every time, whatever the assistant wrote.
So the dashboard writes here, Publish copies draft to published, and customers read the PUBLISHED copy at the app's own address (__wb/content/<name>.json),
even while the app is stopped. The app keeps only what is really its own logic (orders, accounts, payments).
Starter content comes from the project's content.seed.json, loaded once per collection: deleting the samples is never undone by a new version.
"""
import json
import re
import secrets
from typing import Any, Dict, List, Optional

from llm_agent import designs

MAX_ITEMS, MAX_ITEM_BYTES = 2000, 60_000
NUM = (int, float)


def _str(v: Any, n: int) -> str:
    return str(v if v is not None else "")[:n]


def _field(f: Dict[str, Any], v: Any) -> Any:
    t = f["type"]
    if t in ("number", "price"):
        if v in (None, ""):
            return ""
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{f['label']} must be a number.")
        return int(v) if v == int(v) else round(v, 2)
    if t == "toggle":
        return bool(v)
    if t in ("image", "video", "file", "url"):
        v = _str(v, 500).strip()
        if v and not (designs.SRC.fullmatch(v) and not v.startswith("//")):
            raise ValueError(f"{f['label']} must be a web address or an uploaded file.")
        return v
    if t == "color":
        v = _str(v, 12).strip()
        if v and not designs.COLOR.fullmatch(v):
            raise ValueError(f"{f['label']} must be a colour.")
        return v
    if t == "select":
        v = _str(v, 40)
        if v and v not in f.get("options", []):
            raise ValueError(f"{f['label']} must be one of the choices.")
        return v
    if t == "date":
        v = _str(v, 10)
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError(f"{f['label']} must be a date.")
        return v
    return _str(v, 5000 if t == "longtext" else 300).strip()


def clean_item(collection: Dict[str, Any], raw: Any, lenient: bool = False) -> Dict[str, Any]:
    """Only the declared fields, each coerced to its type. Raises ValueError with a sentence the owner can read.
    lenient (starter content from the assistant): a bad value becomes empty instead of failing, and an entry without a title is refused."""
    if not isinstance(raw, dict):
        raise ValueError("That is not a valid entry.")
    out: Dict[str, Any] = {}
    for f in collection["fields"]:
        try:
            v = _field(f, raw.get(f["key"]))
        except ValueError:
            if not lenient:
                raise
            v = ""
        if f.get("required") and v in ("", None) and not lenient:
            raise ValueError(f"{f['label']} is needed.")
        out[f["key"]] = v
    if lenient and out.get(collection.get("title", ""), "") in ("", None):
        raise ValueError("A starter entry needs its title.")
    if raw.get("sample"):
        out["sample"] = True
    if len(json.dumps(out)) > MAX_ITEM_BYTES:
        raise ValueError("That entry is too big.")
    return out


class ContentStore:
    def __init__(self, db) -> None:
        self.db = db

    @staticmethod
    def _sid(collection: Dict[str, Any], item: Dict[str, Any]) -> str:
        """A starter entry is known by its title, so a later version of the file adds NEW entries only: an entry the owner deleted or edited is never brought back or duplicated."""
        return re.sub(r"\s+", " ", str(item.get(collection.get("title", ""), "")).strip().lower())[:120]

    async def seed(self, app_id: str, schema: Dict[str, Any], raw: bytes) -> None:
        """Starter entries from content.seed.json: {"dishes": [{...}, ...]}. Flagged sample, published at once. Entries added to the file later are added; nothing the owner deleted returns."""
        try:
            data = json.loads((raw or b"{}").decode("utf-8", "replace")[:2_000_000])
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        for c in schema.get("collections", []):
            rows = data.get(c["name"])
            if c.get("store") != "platform" or not isinstance(rows, list):
                continue
            known = {r["sid"] for r in await self.db.fetchall("SELECT sid FROM app_content_seed_ids WHERE app_id=? AND collection=?", (app_id, c["name"]))}
            if not known and await self.db.fetchone("SELECT 1 FROM app_content_seeded WHERE app_id=? AND collection=?", (app_id, c["name"])):
                for r in await self.db.fetchall("SELECT draft FROM app_content WHERE app_id=? AND collection=?", (app_id, c["name"])):    # seeded by an older version: learn what is there
                    sid = self._sid(c, json.loads(r["draft"]))
                    known.add(sid)
                    await self.db.execute("INSERT OR IGNORE INTO app_content_seed_ids(app_id, collection, sid) VALUES (?,?,?)", (app_id, c["name"], sid))
            await self.db.execute("INSERT OR IGNORE INTO app_content_seeded(app_id, collection) VALUES (?,?)", (app_id, c["name"]))
            last = (await self.db.fetchone("SELECT COALESCE(MAX(pos), -1) AS p FROM app_content WHERE app_id=? AND collection=?", (app_id, c["name"])))["p"]
            for r in rows[:200]:
                try:
                    item = clean_item(c, r, lenient=True)
                except ValueError:
                    continue
                sid = self._sid(c, item)
                if sid in known:
                    continue
                known.add(sid)
                item["sample"] = True
                text = json.dumps(item)
                last += 1
                await self.db.execute("INSERT INTO app_content_seed_ids(app_id, collection, sid) VALUES (?,?,?)", (app_id, c["name"], sid))
                await self.db.execute("INSERT INTO app_content(app_id, collection, item_id, draft, published, pos) VALUES (?,?,?,?,?,?)",
                                      (app_id, c["name"], secrets.token_hex(6), text, text, last))

    async def items(self, app_id: str, name: str) -> List[Dict[str, Any]]:
        rows = await self.db.fetchall("SELECT item_id, draft FROM app_content WHERE app_id=? AND collection=? AND deleted=0 ORDER BY pos, rowid", (app_id, name))
        return [{**json.loads(r["draft"]), "id": r["item_id"]} for r in rows]

    async def published(self, app_id: str, name: str) -> List[Dict[str, Any]]:
        rows = await self.db.fetchall("SELECT item_id, published FROM app_content WHERE app_id=? AND collection=? AND published!='' ORDER BY pos, rowid", (app_id, name))
        return [{**{k: v for k, v in json.loads(r["published"]).items() if k != "sample"}, "id": r["item_id"]} for r in rows]

    async def create(self, app_id: str, collection: Dict[str, Any], raw: Any) -> Dict[str, Any]:
        item = clean_item(collection, raw)
        n = await self.db.fetchone("SELECT COUNT(*) AS n, COALESCE(MIN(pos), 0) AS lo FROM app_content WHERE app_id=? AND collection=?", (app_id, collection["name"]))
        if n["n"] >= MAX_ITEMS:
            raise ValueError("This list is full. Delete some entries first.")
        iid = secrets.token_hex(6)
        await self.db.execute("INSERT INTO app_content(app_id, collection, item_id, draft, published, pos) VALUES (?,?,?,?,'',?)",
                              (app_id, collection["name"], iid, json.dumps(item), n["lo"] - 1))
        return {**item, "id": iid}

    async def update(self, app_id: str, collection: Dict[str, Any], item_id: str, raw: Any) -> Optional[Dict[str, Any]]:
        row = await self.db.fetchone("SELECT draft FROM app_content WHERE app_id=? AND collection=? AND item_id=? AND deleted=0", (app_id, collection["name"], item_id))
        if not row:
            return None
        merged = {**json.loads(row["draft"]), **(raw if isinstance(raw, dict) else {})}
        if isinstance(raw, dict) and "sample" in raw and not raw["sample"]:
            merged.pop("sample", None)
        item = clean_item(collection, merged)
        await self.db.execute("UPDATE app_content SET draft=? WHERE app_id=? AND collection=? AND item_id=?", (json.dumps(item), app_id, collection["name"], item_id))
        return {**item, "id": item_id}

    async def delete(self, app_id: str, name: str, item_id: str) -> bool:
        row = await self.db.fetchone("SELECT published FROM app_content WHERE app_id=? AND collection=? AND item_id=? AND deleted=0", (app_id, name, item_id))
        if not row:
            return False
        if row["published"]:                                     # customers still see it until Publish
            await self.db.execute("UPDATE app_content SET deleted=1 WHERE app_id=? AND collection=? AND item_id=?", (app_id, name, item_id))
        else:
            await self.db.execute("DELETE FROM app_content WHERE app_id=? AND collection=? AND item_id=?", (app_id, name, item_id))
        return True

    async def pending(self, app_id: str) -> bool:
        r = await self.db.fetchone("SELECT 1 FROM app_content WHERE app_id=? AND (deleted=1 OR draft != published) LIMIT 1", (app_id,))
        return bool(r)

    async def publish(self, app_id: str) -> int:
        n = (await self.db.fetchone("SELECT COUNT(*) AS n FROM app_content WHERE app_id=? AND (deleted=1 OR draft != published)", (app_id,)))["n"]
        await self.db.execute("DELETE FROM app_content WHERE app_id=? AND deleted=1", (app_id,))
        await self.db.execute("UPDATE app_content SET published=draft WHERE app_id=?", (app_id,))
        return n

    async def delete_app(self, app_id: str) -> None:
        await self.db.execute("DELETE FROM app_content WHERE app_id=?", (app_id,))
        await self.db.execute("DELETE FROM app_content_seeded WHERE app_id=?", (app_id,))
        await self.db.execute("DELETE FROM app_content_seed_ids WHERE app_id=?", (app_id,))
