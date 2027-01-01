"""Profile photos. The upload is decoded, turned upright, cropped to a square, shrunk and written again as WebP by the server, so what is stored is always a
small, valid picture without metadata (a stranger's file is never served back as it came)."""
import io
import time
from typing import Optional, Tuple

from PIL import Image, ImageOps, UnidentifiedImageError

from llm_agent.db import Database

MAX_UPLOAD = 4 * 1024 * 1024
MAX_PIXELS = 25_000_000
SIZE = 256


class AvatarError(Exception):
    pass


def normalise(raw: bytes) -> bytes:
    if not raw or len(raw) > MAX_UPLOAD:
        raise AvatarError("Choose a picture up to 4 MB.")
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ("PNG", "JPEG", "WEBP", "GIF"):
                raise AvatarError("Use a PNG, JPEG, WebP or GIF picture.")
            if im.width * im.height > MAX_PIXELS:
                raise AvatarError("That picture is too large. Use one under 25 megapixels.")
            im.seek(0)
            im = ImageOps.exif_transpose(im.convert("RGBA"))
            im = ImageOps.fit(im, (SIZE, SIZE), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, "WEBP", quality=86, method=4)
            return out.getvalue()
    except AvatarError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise AvatarError("That file is not a picture this server can read.")


class Avatars:
    def __init__(self, db: Database):
        self.db = db

    async def set(self, user_id: str, raw: bytes) -> int:
        data = normalise(raw)
        now = time.time()
        await self.db.execute("INSERT INTO user_photos (user_id, data, content_type, updated_at) VALUES (?,?,?,?) "
                              "ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, content_type=excluded.content_type, updated_at=excluded.updated_at",
                              (user_id, data, "image/webp", now))
        return int(now)

    async def get(self, user_id: str) -> Optional[Tuple[bytes, str, int]]:
        row = await self.db.fetchone("SELECT data, content_type, updated_at FROM user_photos WHERE user_id=?", (user_id,))
        return (bytes(row["data"]), row["content_type"], int(row["updated_at"])) if row else None

    async def version(self, user_id: str) -> int:
        row = await self.db.fetchone("SELECT updated_at FROM user_photos WHERE user_id=?", (user_id,))
        return int(row["updated_at"]) if row else 0

    async def delete(self, user_id: str) -> bool:
        return await self.db.execute("DELETE FROM user_photos WHERE user_id=?", (user_id,)) > 0
