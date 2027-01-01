"""Backups of the platform itself: its database (users, chats, apps, saved variables in encrypted form) and its settings file.

The apps' own data has its own backups (backups.py). This one is for the server's disk being lost or damaged. Once a day and on demand, a consistent
copy of the SQLite database (taken with SQLite's backup call, so it is safe while the server is running) and the settings file are packed into one
.tar.gz in data/platform_backups, newest 7 kept. The file holds password hashes and API keys: it is readable by the server's user only, and only an
administrator can download it. It does NOT hold SECRETS_MASTER_KEY, which lives only in the host's environment: keep a copy of that key yourself,
or the saved app variables inside a restored database cannot be read. The folder is on the same disk as the data: download copies and keep them elsewhere.
"""
import asyncio
import os
import re
import tarfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

NAME = re.compile(r"^platform-\d{8}-\d{6}\.tar\.gz$")
KEEP = 7


def folder(db_path: str) -> Path:
    return Path(db_path).parent / "platform_backups"


def _info(f: Path) -> Dict[str, Any]:
    st = f.stat()
    return {"name": f.name, "bytes": st.st_size, "created": st.st_mtime}


def listing(db_path: str) -> List[Dict[str, Any]]:
    d = folder(db_path)
    return sorted((_info(f) for f in d.glob("platform-*.tar.gz") if NAME.match(f.name)), key=lambda x: x["name"], reverse=True) if d.is_dir() else []


def path_of(db_path: str, name: str) -> Optional[Path]:
    """The file for a name from the list, or None. Only names of this exact shape are accepted, so no path can be smuggled in."""
    f = folder(db_path) / (name or "")
    return f if NAME.match(name or "") and f.is_file() else None


def prune(db_path: str, keep: int = KEEP) -> int:
    old = [x["name"] for x in listing(db_path)][keep:]
    for n in old:
        (folder(db_path) / n).unlink(missing_ok=True)
    return len(old)


async def create(db, config_path: str, clock=time.time) -> Dict[str, Any]:
    d = folder(db.path)
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(clock()))
    tmp, out = d / f".{stamp}.db", d / f"platform-{stamp}.tar.gz"
    await db.snapshot(str(tmp))

    def pack() -> None:
        with tarfile.open(out, "w:gz") as t:
            t.add(tmp, arcname="platform.db")
            if config_path and os.path.isfile(config_path):
                t.add(config_path, arcname="config.json")
        os.chmod(out, 0o600)
    try:
        await asyncio.to_thread(pack)
    finally:
        tmp.unlink(missing_ok=True)
    prune(db.path)
    return _info(out)
