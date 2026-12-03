"""The app model and the two tools the assistant builds with: one description, derived files, honest answers."""
import json

import pytest

from llm_agent import app_model as am, platform_check
from llm_agent.project_gate import generated_folder
from llm_agent.tools import app_edit
from llm_agent.tools.file_manager import WorkspaceError, WorkspaceFiles
from tests.test_appkit import b64
from tests.test_apps import make_zip
from tests.test_hosting import master  # noqa: F401  (fixture)

DISHES = [{"op": "add_collection", "name": "dishes", "title": "name", "fields": [{"key": "name", "type": "text", "required": True}, {"key": "price", "type": "price"}, {"key": "photo", "type": "image"}, {"key": "about", "type": "text"}],
           "items": [{"name": f"Dish {i}", "price": i * 10, "about": "tasty", "photo": "https://pics.example/a.jpg"} for i in range(1, 13)]}]
BUILD = [{"op": "set_app", "name": "Chai Corner", "kind": "food", "platforms": ["android", "windows"], "theme": {"brand": "#c4572b"}}, *DISHES,
         {"op": "set_page", "id": "home", "title": "Menu"},
         {"op": "add_section", "page": "home", "template": "hero", "title": "Fresh chai", "button": "Order", "link": "page:offers", "src": "https://pics.example/h.jpg"},
         {"op": "add_section", "page": "home", "template": "chips", "items": ["All", "Hot", "Cold"]},
         {"op": "add_section", "page": "home", "template": "grid", "collection": "dishes"},
         {"op": "add_page", "id": "offers", "title": "Offers", "icon": "🎁", "tab": True, "sections": [{"template": "heading", "text": "Offers"}, {"template": "cta", "title": "10% off", "button": "Claim", "link": "page:home"}]}]


def files_of(model):
    out = {k: v.encode() for k, v in am.derive(model).items()}
    out["index.html"] = b'<div id="wb-app"></div><script src="__wb/render.js"></script>'
    return out


def test_one_model_builds_the_dashboard_the_starter_content_and_both_screens():
    m, notes = am.apply(am.new(), BUILD)
    assert len(notes) == len(BUILD)
    got = files_of(m)
    assert set(got) == {"admin.json", "content.seed.json", "ui.android.json", "ui.windows.json", "index.html"}
    r = platform_check.check(got)
    assert r["problems"] == [] and not [n for n in r["design"] if "overlap" in n], (r["problems"], r["design"])
    assert r["will_show"]["starter_entries"] == {"dishes": 12} and r["will_show"]["pages"]["windows"] == ["Menu (tab)", "Offers (tab)"]
    android, windows = json.loads(got["ui.android.json"]), json.loads(got["ui.windows.json"])
    grid = lambda d: [e for e in d["pages"][0]["elements"] if e["type"] == "list"][0]
    assert grid(android)["cols"] == 2 and grid(windows)["cols"] == 4                       # one section, a layout for each platform
    assert grid(android)["fields"] == {"title": "name", "image": "photo", "price": "price", "sub": "about"} and grid(android)["source"] == "/__wb/content/dishes.json"
    els = android["pages"][0]["elements"]
    assert [e["y"] for e in els] == sorted(e["y"] for e in els)                              # stacked in order, nothing placed by hand


def test_operations_are_all_or_nothing_and_their_errors_say_what_to_do():
    m, _ = am.apply(am.new(), BUILD)
    before = json.dumps(m, sort_keys=True)
    bad = [([{"op": "fly"}], "unknown op"), ([{"op": "add_page", "id": "Bad Id", "platform": "android"}], "lowercase"),
           ([{"op": "add_page", "id": "x1", "title": "X"}, {"op": "add_section", "page": "x1", "template": "grid", "collection": "nope"}], "no list named 'nope'"),
           ([{"op": "add_page", "id": "offers"}], "already has a page"), ([{"op": "add_section", "page": "ghost", "template": "hero"}], "no page 'ghost'"),
           ([{"op": "add_section", "page": "home", "template": "carousel3d"}], "unknown template"), ([{"op": "remove_collection", "name": "dishes"}], "still show"),
           ([{"op": "add_collection", "name": "dishes", "fields": [{"key": "a", "type": "text"}]}], "already exists"), ([{"op": "add_items", "collection": "dishes", "items": [{"price": 1}]}], "no entry was accepted"),
           ([{"op": "update_element", "page": "home", "id": "zzz", "set": {"text": "x"}}], "no element 'zzz'"), ([], "at least one"),
           ([{"op": "add_page", "id": "ios", "platform": "ios"}], "android, windows or both")]
    for ops, why in bad:
        with pytest.raises(am.ModelError) as e:
            am.apply(m, ops)
        assert why in str(e.value), (ops, str(e.value))
    assert json.dumps(m, sort_keys=True) == before                                         # a failed batch changes nothing
    with pytest.raises(am.ModelError, match="Operation 2"):
        am.apply(m, [{"op": "add_page", "id": "okay"}, {"op": "add_page", "id": "okay"}])


def test_edits_keep_links_and_lists_consistent():
    m, _ = am.apply(am.new(), BUILD)
    m, _ = am.apply(m, [{"op": "remove_page", "id": "offers", "platform": "both"}])
    hero = [e for e in m["platforms"]["android"]["pages"][0]["elements"] if e["type"] == "banner"][0]
    assert hero["slides"][0]["link"] == ""                                                  # a link to the removed page is cleared, not left dangling
    m, _ = am.apply(m, [{"op": "update_element", "page": "home", "id": "grid", "platform": "android", "set": {"cols": 3, "limit": 9}}])
    grid = [e for e in m["platforms"]["android"]["pages"][0]["elements"] if e["type"] == "list"][0]
    assert grid["cols"] == 3 and grid["h"] == 3 * 220                                       # the list's height follows its settings
    m, _ = am.apply(m, [{"op": "remove_collection", "name": "dishes", "force": True}])
    assert not [e for p in m["platforms"].values() for pg in p["pages"] for e in pg["elements"] if e["type"] == "list"] and m["collections"] == []
    m, _ = am.apply(m, [{"op": "add_section", "page": "home", "template": "heading", "text": "New top", "at": "top"}])
    ys = [e["y"] for e in m["platforms"]["android"]["pages"][0]["elements"]]
    assert m["platforms"]["android"]["pages"][0]["elements"][-1]["text"] == "New top" and ys[-1] == 12 and min(ys[:-1]) > 12


async def test_the_tools_write_the_generated_files_lock_them_and_read_the_truth_back(tmp_path):
    ws = WorkspaceFiles(str(tmp_path))
    rc = type("RC", (), {"written_files": set()})()
    events = []

    async def emit(*a, **k):
        events.append((a, k))
    ctx = type("Ctx", (), {"files": ws, "rc": rc, "emit": staticmethod(emit)})()
    empty = await app_edit._app_view(ctx, {"path": "chai"})
    assert "No app yet" in empty["note"]
    with pytest.raises(WorkspaceError, match="no platform yet"):
        await app_edit._app_edit(ctx, {"path": "chai", "ops": [{"op": "add_page", "id": "x"}]})
    out = await app_edit._app_edit(ctx, {"path": "chai", "ops": BUILD})
    assert out["problems"] == [] and {"app.model.json", "admin.json", "content.seed.json", "ui.android.json", "ui.windows.json", "index.html", "server.py", "requirements.txt"} <= set(out["files_written"])
    assert out["state"]["lists"][0]["entries"] == 12 and [p["id"] for p in out["state"]["pages"]["android"]] == ["home", "offers"] and "Update in Manage app" in out["next"]
    assert generated_folder(ws, "chai/ui.android.json") == "chai" and generated_folder(ws, "chai/app.py") == ""
    assert (tmp_path / "chai" / "server.py").read_text().count("generated by app_edit") == 1
    again = await app_edit._app_edit(ctx, {"path": "chai", "ops": [{"op": "add_items", "collection": "dishes", "items": [{"name": "Dish 1"}, {"name": "Brand new", "price": 5}]}]})
    assert "1 entries added" in again["changes"][0] and "skipped 1" in again["changes"][0] and again["files_written"] == ["app.model.json", "content.seed.json"]
    view = await app_edit._app_view(ctx, {"path": "chai"})
    assert view["state"]["lists"][0]["entries"] == 13 and view["problems"] == []
    # an app built before the model existed: its model is read back from the generated files
    (tmp_path / "chai" / "app.model.json").unlink()
    imported = await app_edit._app_view(ctx, {"path": "chai"})
    assert "built before" in imported["note"] and imported["state"]["lists"][0]["entries"] == 13 and len(imported["state"]["pages"]["windows"]) == 2
    with pytest.raises(WorkspaceError, match="Operation 1"):
        await app_edit._app_edit(ctx, {"path": "chai", "ops": [{"op": "add_page", "id": "home"}]})


def _project(root):
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and not any(x.startswith(".") for x in p.relative_to(root).parts):
            try:
                out[p.relative_to(root).as_posix()] = p.read_text()
            except UnicodeDecodeError:
                pass
    return out


async def test_a_model_app_runs_without_any_code_and_later_additions_reach_the_owner(env, master, monkeypatch, tmp_path):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    ws = WorkspaceFiles(str(tmp_path))
    rc = type("RC", (), {"written_files": set()})()

    async def emit(*a, **k):
        pass
    ctx = type("Ctx", (), {"files": ws, "rc": rc, "emit": staticmethod(emit)})()
    await app_edit._app_edit(ctx, {"path": "", "ops": BUILD})

    def project():
        return _project(tmp_path)
    owner, visitor = await env.signup("model"), await env.new_client()
    app = (await owner.post("/api/apps/create", json={"name": "Chai Corner", "version": "1.0.0", "project": b64(make_zip(project()))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    try:
        home = await visitor.get(f"/live/{aid}/")
        assert home.status_code == 200 and "__wb/render.js" in home.text                      # the generated server serves the shell
        assert (await visitor.get(f"/live/{aid}/app.model.json")).status_code == 404         # and nothing else of the project
        assert len((await visitor.get(f"/live/{aid}/__wb/content/dishes.json")).json()["items"]) == 12
        assert [p["id"] for p in (await visitor.get(f"/live/{aid}/__wb/design/android.json")).json()["pages"]] == ["home", "offers"]
        base = "/" + (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()["url"].split("/", 3)[3].rstrip("/")
        assert (await visitor.get(base + "/design")).status_code in (404, 405)                 # the owner has Edit app and Preview, no design editor
        assert (await visitor.get(f"/live/{aid}/__wb/design/windows.json")).status_code == 200
        # the owner deletes an entry; then the assistant adds a page and entries later
        mine = (await visitor.get(base + "/api/dishes")).json()["items"]
        await visitor.delete(base + f"/api/dishes/{mine[0]['id']}")
        await app_edit._app_edit(ctx, {"path": "", "ops": [{"op": "add_items", "collection": "dishes", "items": [{"name": "Late dish", "price": 99}]},
                                                           {"op": "add_page", "id": "gallery", "title": "Gallery", "tab": True, "sections": [{"template": "heading", "text": "Gallery"}]}]})
        up = await owner.post("/api/apps/manage/details", headers=auth, json={"version": "1.0.1", "name": "", "project": b64(make_zip(project()))})
        assert up.status_code == 200, up.text
        assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
        names = [i["name"] for i in (await visitor.get(f"/live/{aid}/__wb/content/dishes.json")).json()["items"]]
        assert "Late dish" in names and "Dish 1" not in names and len(names) == 12             # new entry added, the owner's deletion kept
        pages = (await visitor.get(f"/live/{aid}/__wb/design/android.json")).json()["pages"]
        assert [p["id"] for p in pages] == ["home", "offers", "gallery"]      # the new page is live after the update
        assert "Gallery" in json.dumps((await visitor.get(f"/live/{aid}/__wb/design/windows.json")).json())
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)


async def test_an_app_with_screens_but_no_lists_still_has_a_dashboard(env, master, monkeypatch, tmp_path):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    ws = WorkspaceFiles(str(tmp_path))
    rc = type("RC", (), {"written_files": set()})()

    async def emit(*a, **k):
        pass
    ctx = type("Ctx", (), {"files": ws, "rc": rc, "emit": staticmethod(emit)})()
    await app_edit._app_edit(ctx, {"path": "", "ops": [{"op": "set_app", "name": "Plain", "platforms": ["android"]}, {"op": "add_section", "page": "home", "template": "heading", "text": "Hello"}]})
    owner, visitor = await env.signup("plain"), await env.new_client()
    project = _project(tmp_path)
    assert "admin.json" not in project
    app = (await owner.post("/api/apps/create", json={"name": "Plain", "version": "1.0.0", "project": b64(make_zip(project))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    try:
        opened = (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()
        assert opened["dashboard"] is True
        base = "/" + opened["url"].split("/", 3)[3].rstrip("/")
        assert (await visitor.get(base + "/schema")).json()["collections"] == []
        assert (await visitor.get(f"/live/{aid}/__wb/design/android.json")).status_code == 200
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)
