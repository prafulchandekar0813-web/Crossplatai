"""The Designer is gone; apps built earlier from a Manager design keep opening, editing and generating files."""
import json
from pathlib import Path

import pytest

from llm_agent import app_model

ROOT = Path(__file__).resolve().parent.parent / "llm_agent"


def test_designer_files_and_tools_are_gone():
    for rel in ("design_library.py", "design_defaults.py", "web_ui/designer.html", "web_ui/js/designer.js"):
        assert not (ROOT / rel).exists(), rel
    from llm_agent.tools import registry
    src = (ROOT / "tools/registry.py").read_text()
    assert "design_library" not in src and "use_design" not in src and "design_direction" in src
    assert "designer" not in (ROOT / "web_ui/js/app.js").read_text().lower()


async def test_designer_routes_are_gone(env):
    c = await env.signup("nodesigner")
    for path in ("/api/designer/designs", "/designer.html"):
        assert (await c.get(path)).status_code in (401, 403, 404)


def test_an_app_built_from_an_old_design_still_edits_and_generates():
    m = app_model.new("Chai Corner", "food")
    m, _ = app_model.apply(m, [{"op": "set_app"}])
    old = json.loads(json.dumps(m))
    old["platforms"] = {"android": {"pages": [{"id": "home", "title": "Home", "tab": True, "elements": [{"id": "t", "type": "text", "text": "Welcome"}]}],
                                    "from": {"id": "abc123", "name": "Ready food design"}}}
    loaded = app_model.load(json.dumps(old))
    assert loaded["platforms"]["android"]["from"]["name"] == "Ready food design"
    new, _ = app_model.apply(loaded, [{"op": "set_app", "name": "Chai Corner 2"}])
    files = app_model.derive(new)
    assert "ui.android.json" in files and "Welcome" in files["ui.android.json"]
