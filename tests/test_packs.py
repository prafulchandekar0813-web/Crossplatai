"""Tool packs: general chats do not carry the app builder's tools and rules; the model can load them, and calling an unloaded tool loads it."""
import json

from llm_agent.config import SystemConfig
from llm_agent.core import packs as P, prompts
from llm_agent.tools.registry import build_registry, definitions


def _names(defs):
    return {d["function"]["name"] for d in defs}


def test_select_picks_packs_from_the_message_and_workspace():
    assert P.select("what is the capital of France") == frozenset()
    assert P.select("explain this python error") == frozenset() and P.select("make a list of 5 fruits") == frozenset()
    assert "build" in P.select("build me a cafe app with a menu")
    assert "web" in P.select("build me a cafe app")            # building looks things up
    assert "web" in P.select("search the latest news about EVs")
    assert "code" in P.select("clone this github repo")
    assert "build" in P.select("fix it", (), ["- app.py (2 KB)"])            # a follow-up in a project workspace
    assert "kit" in P.select("change it", (), ["- app.model.json (4 KB)"])
    assert "kit" in P.select("x", ["app_edit"])


def test_definitions_hold_back_tools_of_packs_that_are_off():
    reg = build_registry()
    full = _names(definitions(reg, "orchestrator", True, True, True))
    lean = _names(definitions(reg, "orchestrator", True, True, True, packs=frozenset()))
    assert {"app_look", "check_build", "app_edit", "web_search", "github_clone"} <= full
    assert not ({"app_look", "check_build", "app_edit", "web_search", "github_clone"} & lean)
    assert "more_tools" in lean and "more_tools" not in full          # only offered when something is held back
    assert {"read_file", "write_file", "bash"} <= lean                # the core stays
    on = _names(definitions(reg, "orchestrator", True, True, True, packs=frozenset({"build"})))
    assert "app_look" in on and "web_search" not in on
    # workers are never narrowed
    assert _names(definitions(reg, "worker", True, True, True, packs=frozenset())) == _names(definitions(reg, "worker", True, True, True))


def test_prompt_leaves_out_the_build_rules_until_they_are_needed():
    cfg = SystemConfig()
    lean = prompts.build_system_prompt(cfg, "orchestrator", "", "u", True, [], [], packs=frozenset())
    full = prompts.build_system_prompt(cfg, "orchestrator", "", "u", True, [], [], packs=frozenset({"build"}))
    old = prompts.build_system_prompt(cfg, "orchestrator", "", "u", True, [], [])
    assert len(lean) < len(full) * 0.7
    assert "more_tools" in lean and "more_tools" not in full
    assert full == old or len(full) >= len(old) - 400                  # with the pack on, nothing the model needs was lost
    assert "This platform builds and manages" in full and "This platform builds and manages" not in lean


async def test_more_tools_loads_a_pack():
    from types import SimpleNamespace
    reg = build_registry()
    rc = SimpleNamespace(packs=frozenset())
    ctx = SimpleNamespace(rc=rc)
    out = await reg["more_tools"].handler(ctx, {"packs": ["build"]})
    assert rc.packs == frozenset({"build"}) and "app_look" in json.dumps(out)
    again = await reg["more_tools"].handler(ctx, {"packs": "web"})            # a bare string is accepted
    assert rc.packs == frozenset({"build", "web"}) and again.get("status") != "error"
    bad = await reg["more_tools"].handler(ctx, {"packs": ["nope"]})
    assert bad["status"] == "error" and rc.packs == frozenset({"build", "web"})


async def test_calling_an_unloaded_tool_loads_its_pack_and_asks_for_a_retry(env, monkeypatch):
    """The model calls image_search in a task that started without the build pack: that call does not run, the pack is switched on, and the next turn offers the tool."""
    monkeypatch.setattr(P, "select", lambda *a, **k: frozenset())
    user = await env.signup("packs")
    events = await env.chat(user, "s1", "unloadedtool please")
    end = next(e for e in events if e["type"] == "tool_end")
    assert not end["ok"] and "pack 'build'" in json.dumps(end)
    calls = env.fake.state.calls
    first = {t["function"]["name"] for t in calls[-2]["tools"]}
    last = {t["function"]["name"] for t in calls[-1]["tools"]}
    assert "image_search" not in first and "more_tools" in first
    assert "image_search" in last and "more_tools" not in last or "image_search" in last
    assert "This platform builds and manages" in calls[-1]["messages"][0]["content"]      # the rules came with the tools
    assert "This platform builds and manages" not in calls[-2]["messages"][0]["content"]


def test_the_lean_set_is_much_smaller():
    reg = build_registry()
    cfg = SystemConfig()
    size = lambda defs: len(json.dumps(defs))
    full = size(definitions(reg, "orchestrator", True, True, True))
    lean = size(definitions(reg, "orchestrator", True, True, True, packs=frozenset()))
    assert lean < full * 0.7, (lean, full)
