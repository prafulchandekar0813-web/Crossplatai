"""Reading a project folder of the workspace for the checks and the app tools: one place, one set of skipped folders."""
from pathlib import Path
from typing import Any, Dict

SKIP = {"venv", ".venv", "node_modules", "__pycache__", ".git", "data", "build", "dist", ".next"}


def collect(files: Any, path: str, text: bool, max_bytes: int, limit: int) -> Dict[str, Any]:
    root: Path = files.resolve(path or "", allow_root=True)
    out: Dict[str, Any] = {}
    if not root.is_dir():
        return out
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if f.is_file() and not (set(rel.parts[:-1]) & SKIP) and f.stat().st_size <= max_bytes and len(out) < limit:
            try:
                out[rel.as_posix()] = f.read_text("utf-8") if text else f.read_bytes()
            except (UnicodeDecodeError, OSError):
                pass
    return out


def collect_bytes(files: Any, path: str) -> Dict[str, bytes]:
    return collect(files, path, False, 400_000, 1500)
