"""The Managers' design library: who can use it, what is kept, what the assistant gets (design_library.py)."""
import json

from llm_agent import design_library, designs


async def login_admin(env):
    admin = await env.new_client()
    assert (await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})).status_code == 200
    return admin


def lib_design():
    return {"theme": {"brand": "#2b8a3e"}, "pages": [
        {"id": "shop", "title": "{brand} Shop", "tab": True, "top": {"title": "{brand}"}, "events": [{"on": "open", "do": [{"act": "toast", "text": "Welcome"}]}], "elements": [
            {"id": "hero", "type": "banner", "x": 4, "y": 10, "w": 92, "h": 150, "slides": [{"title": "Welcome to {brand}", "button": "Go", "link": "page:cart"}]},
            {"id": "grid", "type": "list", "x": 4, "y": 180, "w": 92, "source": "/__wb/content/products.json", "fields": {"title": "name", "price": "price", "image": "image"}, "filter": "category", "cols": 2, "limit": 4, "cardH": 150}]},
        {"id": "cart", "title": "Cart", "tab": True, "elements": [
            {"id": "go", "type": "button", "x": 10, "y": 20, "w": 80, "h": 44, "label": "Order at {brand}", "events": [{"on": "tap", "do": [{"act": "popup", "title": "Thanks"}, {"act": "go", "page": "shop"}]}]}]}]}


def test_needs_problems_and_adapt_keep_layout_and_events():
    d = designs.clean(lib_design())
    assert design_library.needs(d) == {"products": {"fields": ["name", "price", "image", "category"], "filters": ["category"]}}
    assert design_library.problems(d) == []
    broken = json.loads(json.dumps(d))
    broken["pages"][1]["elements"][0]["events"][0]["do"][1]["page"] = "ghost"
    assert any("ghost" in p for p in design_library.problems(broken))
    out = design_library.adapt(d, brand="Pureplume", theme={"brand": "#e23744"}, collections={"products": "dishes"}, fields={"products": {"name": "title", "category": "cat"}})
    lst = out["pages"][0]["elements"][1]
    assert lst["source"] == "/__wb/content/dishes.json" and lst["fields"]["title"] == "title" and lst["filter"] == "cat"
    assert out["theme"]["brand"] == "#e23744" and out["pages"][0]["top"]["title"] == "Pureplume"
    assert out["pages"][1]["elements"][0]["label"] == "Order at Pureplume"
    # layout and behaviour are untouched
    assert out["pages"][0]["elements"][1]["x"] == d["pages"][0]["elements"][1]["x"] and out["pages"][1]["elements"][0]["events"] == d["pages"][1]["elements"][0]["events"]
    assert d["pages"][0]["top"]["title"] == "{brand}"                          # the original is not changed


async def test_only_managers_use_the_designer_and_each_edits_their_own(env):
    admin, kim, lee, plain = await login_admin(env), await env.signup("kim"), await env.signup("lee"), await env.signup("pat")
    for u in ("kim", "lee"):
        assert (await admin.post(f"/api/admin/users/{u}/manager", json={"manager": True})).status_code == 200
    assert (await plain.get("/api/designer/designs")).status_code == 403
    assert (await plain.post("/api/designer/designs", json={"name": "x", "platform": "android"})).status_code == 403
    made = (await kim.post("/api/designer/designs", json={"name": "Fresh grocery", "platform": "android", "kind": "shop", "note": "grocery and food shops"}))
    assert made.status_code == 200, made.text
    did = made.json()["id"]
    assert (await lee.get(f"/api/designer/designs/{did}")).json()["mine"] is False
    assert (await lee.put(f"/api/designer/designs/{did}", json={"name": "Stolen"})).status_code == 403
    assert (await lee.delete(f"/api/designer/designs/{did}")).status_code == 403
    assert (await kim.put(f"/api/designer/designs/{did}", json={"design": lib_design()})).status_code == 200
    assert (await admin.put(f"/api/designer/designs/{did}", json={"note": "grocery, food, shops"})).status_code == 200
    assert (await kim.post("/api/designer/designs", json={"name": "x", "platform": "ios"})).status_code == 400


async def test_ready_needs_a_sound_design_and_an_edit_that_breaks_it_takes_it_out_of_use(env):
    admin, kim = await login_admin(env), await env.signup("kim2")
    await admin.post("/api/admin/users/kim2/manager", json={"manager": True})
    did = (await kim.post("/api/designer/designs", json={"name": "Shop", "platform": "windows", "kind": "shop"})).json()["id"]
    assert (await kim.put(f"/api/designer/designs/{did}", json={"ready": True})).status_code == 200          # the starter page has an element
    await kim.put(f"/api/designer/designs/{did}", json={"design": lib_design()})
    assert (await kim.put(f"/api/designer/designs/{did}", json={"ready": True})).json()["ready"] is True
    bad = lib_design()
    bad["pages"][1]["elements"] = []
    after = (await kim.put(f"/api/designer/designs/{did}", json={"design": bad})).json()
    assert after["ready"] is False and any("empty" in p for p in after["problems"])
    assert (await kim.put(f"/api/designer/designs/{did}", json={"ready": True})).status_code == 400


async def test_designer_sections_samples_and_copies_stay_on_one_platform(env):
    admin, kim = await login_admin(env), await env.signup("kim3")
    await admin.post("/api/admin/users/kim3/manager", json={"manager": True})
    did = (await kim.post("/api/designer/designs", json={"name": "Shop", "platform": "android", "kind": "shop"})).json()["id"]
    page = (await kim.get(f"/api/designer/designs/{did}")).json()["design"]["pages"][0]["id"]
    r = await kim.post(f"/api/designer/designs/{did}/ops", json={"ops": [{"op": "add_section", "page": page, "template": "rail_grid", "collection": "products", "by": "category"}]})
    assert r.status_code == 200, r.text
    assert any(e["type"] == "list" and e["source"] == "/__wb/content/products.json" for e in r.json()["design"]["pages"][0]["elements"])
    assert (await kim.post(f"/api/designer/designs/{did}/ops", json={"ops": [{"op": "remove_collection", "name": "products"}]})).status_code == 400
    sample = (await kim.get("/api/designer/sample/__wb/content/products.json")).json()["items"]
    assert len(sample) >= 8 and "name" in sample[0]
    copy = (await kim.post("/api/designer/designs", json={"copy_from": did, "name": "Copy", "platform": "windows"})).json()
    assert copy["platform"] == "android"                                                                      # a copy never crosses platforms


async def test_the_assistant_finds_a_ready_design_and_uses_it_with_its_own_brand_and_list(env, tmp_path):
    import pytest
    from llm_agent.tools import app_edit
    from llm_agent.tools.file_manager import WorkspaceError, WorkspaceFiles
    lib = env.orch.hosting.library
    ready = await lib.create("kim", "android", "Fresh grocery", "shop", "grocery and food shops", lib_design())
    await lib.update(ready["id"], ready=True)
    draft = await lib.create("kim", "windows", "Wide shop", "shop", "", lib_design())          # never made ready: the assistant must not see it
    rc = type("RC", (), {"written_files": set()})()

    async def emit(*a, **k):
        pass
    ws = WorkspaceFiles(str(tmp_path))
    ctx = type("Ctx", (), {"files": ws, "rc": rc, "emit": staticmethod(emit), "design_lib": lib})()
    found = await app_edit._design_library(ctx, {"kind": "shop"})
    mine = [d for d in found["designs"] if d["id"] == ready["id"]]
    assert len(found["designs"]) == 3 and mine and mine[0]["note"].startswith("grocery")          # the two built-in shop designs and this one
    assert draft["id"] not in [d["id"] for d in (await app_edit._design_library(ctx, {"platform": "windows"}))["designs"]]       # a draft is never offered
    one = (await app_edit._design_library(ctx, {"id": ready["id"]}))["design"]
    assert one["needs"]["products"]["filters"] == ["category"] and any("tap" in line for line in one["pages"][1]["elements"])
    with pytest.raises(WorkspaceError, match="no ready design"):
        await app_edit._design_library(ctx, {"id": draft["id"]})
    with pytest.raises(WorkspaceError, match="no ready design"):
        await app_edit._app_edit(ctx, {"path": "bake", "use_design": [{"id": draft["id"]}], "ops": [{"op": "set_app", "name": "Bake"}]})
    dishes = {"op": "add_collection", "name": "dishes", "title": "title", "fields": [{"key": "title", "type": "text"}, {"key": "price", "type": "price"}, {"key": "image", "type": "image"}, {"key": "cat", "type": "select", "options": ["Bread", "Cake"]}],
              "items": [{"title": "Loaf", "price": 4, "cat": "Bread"}, {"title": "Cake", "price": 9, "cat": "Cake"}]}
    out = await app_edit._app_edit(ctx, {"path": "bake", "ops": [{"op": "set_app", "name": "Bake House", "kind": "food", "platforms": ["android"]}, dishes],
                                         "use_design": [{"id": ready["id"], "brand": "Bake House", "theme": {"brand": "#e23744"}, "collections": {"products": "dishes"}, "fields": {"products": {"name": "title", "category": "cat"}}}]})
    assert out["problems"] == [], out["problems"]
    ui = json.loads((tmp_path / "bake" / "ui.android.json").read_text())
    assert ui["theme"]["brand"] == "#e23744" and ui["pages"][0]["top"]["title"] == "Bake House"
    lst = ui["pages"][0]["elements"][1]
    assert lst["source"] == "/__wb/content/dishes.json" and lst["filter"] == "cat" and lst["fields"]["title"] == "title"
    assert ui["pages"][1]["elements"][0]["events"][0]["do"][1] == {"act": "go", "page": "shop"} and ui["pages"][0]["events"][0]["on"] == "open"      # behaviour as the Manager made it
    assert "Fresh grocery" in json.dumps(out["changes"])
    view = await app_edit._app_view(ctx, {"path": "bake"})
    assert view["problems"] == [] and view["state"]["pages"]["android"][0]["id"] == "shop"
    saved = await app_edit._app_brief(ctx, {"path": "bake", "action": "save", "brief": {"what": "Bakery", "platforms": ["android"], "brand": "Bake House", "features": ["menu", "order online"]}})
    assert saved["ask_the_customer"] and (tmp_path / "bake" / "app.brief.json").exists()               # something is still unclear: ask before building
    rev = await app_edit._app_brief(ctx, {"path": "bake", "action": "review"})
    assert any("not confirmed" in p for p in rev["problems"]) and rev["ready"] is False
    again = await app_edit._app_brief(ctx, {"path": "bake", "action": "save", "brief": {**saved["brief"], "look": "warm", "confirmed": True}})
    assert again["ask_the_customer"] == [] and "Build the app" in again["next"]


async def test_app_look_measures_the_drawn_screens(tmp_path):
    from llm_agent import app_look
    ui = {"theme": {}, "pages": [{"id": "home", "title": "Home", "tab": True, "elements": [
        {"id": "ok", "type": "text", "x": 5, "y": 10, "w": 90, "h": 40, "text": "Fits"},
        {"id": "long", "type": "text", "x": 5, "y": 60, "w": 30, "h": 20, "text": "A very long sentence that cannot fit into such a small box at all, however hard it tries " * 3},
        {"id": "tiny", "type": "text", "x": 5, "y": 90, "w": 90, "h": 20, "text": "Fine print", "style": {"size": 9}},
        {"id": "menu", "type": "list", "x": 4, "y": 120, "w": 92, "source": "/__wb/content/dishes.json", "fields": {"title": "name"}, "cols": 2, "limit": 4, "cardH": 120},
        {"id": "gone", "type": "list", "x": 4, "y": 420, "w": 92, "source": "/__wb/content/nothing.json", "fields": {"title": "name"}, "cols": 2, "limit": 4, "cardH": 120}]}]}
    res = await app_look.look({"ui.android.json": json.dumps(ui).encode(), "content.seed.json": json.dumps({"dishes": [{"name": "Tea"}, {"name": "Cake"}]}).encode()})
    if not res["available"]:
        import pytest
        pytest.skip(res["note"])
    text = " | ".join(res["findings"])
    assert "smaller than 12px" in text and "tiny" in text and "the list shows no entries: gone" in text
    assert "overlap" not in text, "long text wraps and pushes what is below it down, so nothing overlaps"
    assert "does not fit" not in text and "menu" not in text and "tab bar" not in text


def test_the_designer_page_has_no_inline_script_the_site_policy_would_block():
    import re
    from pathlib import Path
    html = (Path(__file__).parent.parent / "llm_agent" / "web_ui" / "designer.html").read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>\s*\S", html), "script-src 'self' blocks inline scripts: keep the code in js/designer.js"
    assert 'src="/js/designer.js"' in html


async def test_six_built_in_designs_exist_and_the_assistant_can_apply_one(env, tmp_path):
    from llm_agent import design_defaults
    from llm_agent.tools import app_edit
    from llm_agent.tools.file_manager import WorkspaceFiles
    admin, kim = await login_admin(env), await env.signup("kim9")
    await admin.post("/api/admin/users/kim9/manager", json={"manager": True})
    got = (await kim.get("/api/designer/designs")).json()["designs"]
    built = [d for d in got if d["builtin"]]
    assert sorted(d["builtin"] for d in built) == sorted(k for k, _, _ in design_defaults.all_defaults()) and all(d["ready"] for d in built)
    assert {(d["kind"], d["platform"]) for d in built} == {(k, p) for k in ("shop", "food", "booking") for p in ("android", "windows")}
    shop = next(d for d in built if d["builtin"] == "shop-android")
    assert (await kim.put(f"/api/designer/designs/{shop['id']}", json={"name": "Mine"})).status_code == 403           # only the administrator edits the originals
    assert (await kim.delete(f"/api/designer/designs/{shop['id']}")).status_code == 403
    assert (await admin.delete(f"/api/designer/designs/{shop['id']}")).status_code == 400                             # and nobody deletes them
    copy = await kim.post("/api/designer/designs", json={"copy_from": shop["id"], "name": "My shop"})
    assert copy.status_code == 200 and copy.json()["mine"] is True and copy.json()["builtin"] == ""                  # a Manager changes a copy
    again = (await kim.get("/api/designer/designs")).json()["designs"]
    assert len([d for d in again if d["builtin"]]) == 6

    lib = env.orch.hosting.library
    ws = WorkspaceFiles(str(tmp_path))
    ctx = type("Ctx", (), {"files": ws, "rc": type("RC", (), {"written_files": set()})(), "design_lib": lib})()

    async def emit(*a, **k):
        pass
    ctx.emit = emit
    ids = {d["builtin"]: d["id"] for d in built}
    prods = {"op": "add_collection", "name": "products", "title": "name", "fields": [{"key": "name", "type": "text"}, {"key": "price", "type": "price"}, {"key": "image", "type": "image"}, {"key": "category", "type": "select", "options": ["Bread", "Cake"]}],
             "items": [{"name": "Loaf", "price": 4, "category": "Bread"}, {"name": "Cake", "price": 9, "category": "Cake"}]}
    cats = {"op": "add_collection", "name": "categories", "title": "name", "fields": [{"key": "name", "type": "text"}, {"key": "image", "type": "image"}], "items": [{"name": "Bread"}, {"name": "Cake"}]}
    out = await app_edit._app_edit(ctx, {"path": "shop", "ops": [{"op": "set_app", "name": "Bake House", "kind": "shop", "platforms": ["android", "windows"]}, prods, cats],
                                         "use_design": [{"id": ids["shop-android"], "brand": "Bake House", "theme": {"brand": "#c2410c"}}, {"id": ids["shop-windows"], "brand": "Bake House", "theme": {"brand": "#c2410c"}}]})
    assert out["problems"] == [], out["problems"]
    for platform in ("android", "windows"):
        ui = json.loads((tmp_path / "shop" / f"ui.{platform}.json").read_text())
        assert ui["theme"]["brand"] == "#c2410c" and ui["pages"][0]["top"]["title"] == "Bake House" and "{brand}" not in json.dumps(ui)
        assert any(e.get("events") for p in ui["pages"] for e in p["elements"]) and any(p.get("events") for p in ui["pages"])
    cols = {c["name"]: c for c in json.loads((tmp_path / "shop" / "admin.json").read_text())["collections"]}
    assert cols["orders"].get("private") is True                                                                       # the design's cart got its private orders list
    win = json.loads((tmp_path / "shop" / "ui.windows.json").read_text())
    rail = next(e for e in win["pages"][1]["elements"] if e["type"] == "rail")
    assert rail["items"] == ["All", "Bread", "Cake"]                                                                   # the rail lists this app's categories, not the sample ones
    android = json.loads((tmp_path / "shop" / "ui.android.json").read_text())
    assert next(e for e in android["pages"][1]["elements"] if e["type"] == "chips")["items"] == ["All", "Bread", "Cake"]
    assert next(e for e in android["pages"][1]["elements"] if e["type"] == "list")["filter"] == "category"


async def test_every_built_in_design_draws_cleanly_on_its_own_platform():
    import pytest
    from llm_agent import app_look, design_defaults
    seed = {n: design_library.sample_items(n) for n in ("products", "categories")}
    for key, name, d in design_defaults.all_defaults():
        assert design_library.problems(d) == [], (key, design_library.problems(d))
        res = await app_look.look({f"ui.{key.split('-')[1]}.json": json.dumps(d).encode(), "content.seed.json": json.dumps(seed).encode()})
        if not res["available"]:
            pytest.skip(res["note"])
        assert res["findings"] == [], (key, res["findings"])


def test_the_brief_asks_what_is_missing_and_reviews_against_the_real_app():
    from llm_agent import app_brief, app_model
    b = app_brief.clean({"what": "A bakery", "platforms": ["android", "ios"], "features": ["order online", "contact page"], "brand": "Crumb"})
    assert b["platforms"] == ["android"]                                   # only platforms we build for
    assert any("feel" in q for q in app_brief.gaps(b)) and len(app_brief.gaps(app_brief.clean({}))) <= 4
    model = app_model.new("Crumb", "shop")
    res = app_brief.review(b, model)
    text = " | ".join(res["problems"])
    assert "not confirmed" in text and "no Android pages" in text and "Promised in the brief but not in the app: order online" in text
    model, _ = app_model.apply(model, [{"op": "set_app", "name": "Crumb", "kind": "shop", "platforms": ["android"]},
                                       {"op": "add_collection", "name": "products", "label": "Products", "title": "name", "fields": [{"key": "name", "type": "text", "label": "Name"}, {"key": "price", "type": "price", "label": "Price"}], "items": [{"name": "Loaf", "price": 4}]},
                                       {"op": "add_page", "platform": "android", "id": "cart", "title": "Cart", "tab": True, "sections": [{"template": "cart"}]},
                                       {"op": "add_page", "platform": "android", "id": "hi", "title": "Contact", "tab": True, "sections": [{"template": "heading", "text": "Crumb bakery"}]}])
    res = app_brief.review({**b, "confirmed": True}, model)
    assert not any("Promised" in p or "confirmed" in p or "Android" in p for p in res["problems"]), res["problems"]
    assert {f["feature"]: f["verdict"] for f in res["features"]}["order online"] == "found"


def test_the_model_can_describe_lists_in_any_common_shape_and_replace_the_designs_orders_list():
    import pytest
    from llm_agent import app_model
    m, _ = app_model.apply(app_model.new(), [{"op": "set_app", "name": "Pure", "platforms": "android and windows", "theme": {"primary": "#d6336c"}}])
    assert sorted(m["platforms"]) == ["android", "windows"] and m["theme"]["brand"] == "#d6336c"
    m, _ = app_model.apply(m, [{"op": "add_collection", "name": "products", "fields": {"name": "string", "price": "number", "photo": "image"}, "items": [{"name": "Apple", "price": 3}]},
                               {"op": "add_collection", "name": "categories", "fields": ["name", "photo"]}])
    assert [f["key"] for f in m["collections"][0]["fields"]] == ["name", "price", "photo"] and m["collections"][0]["items"]
    app_model.section(m, "cart", {"collection": "orders"}, False)                          # what use_design does for a design's cart
    m, notes = app_model.apply(m, [{"op": "add_collection", "name": "orders", "private": True, "fields": [{"name": "customer", "type": "text"}, {"name": "items", "type": "textarea"}, {"name": "total", "type": "money"}]}])
    assert "created" in notes[0] and [c["name"] for c in m["collections"]].count("orders") == 1
    with pytest.raises(app_model.ModelError, match="already exists"):
        app_model.apply(m, [{"op": "add_collection", "name": "products", "fields": ["name"]}])          # a real list with entries is never silently replaced
    with pytest.raises(app_model.ModelError, match="nothing was changed"):
        app_model.apply(m, [{"op": "update_element", "page": 5, "id": ["x"]}])


async def test_an_app_started_in_the_wrong_folder_can_be_moved_and_files_read_together(tmp_path):
    import pytest
    from types import SimpleNamespace
    from llm_agent import app_model
    from llm_agent.tools import app_edit, registry
    from llm_agent.tools.file_manager import WorkspaceFiles
    ctx = SimpleNamespace(files=WorkspaceFiles(tmp_path), rc=SimpleNamespace(written_files=set()), emit=lambda *a, **k: _noop(), design_lib=None, cfg=SimpleNamespace(context=SimpleNamespace(max_tool_output_length=8000)))
    (tmp_path / "pureplume").mkdir()
    (tmp_path / "pureplume" / "app.py").write_text("print('hi')\n")
    await app_edit._app_edit(ctx, {"ops": [{"op": "set_app", "name": "Pureplume", "kind": "shop", "platforms": ["android"]}]})      # started at the root by mistake
    assert (tmp_path / "ui.android.json").exists()
    from llm_agent import project_gate
    with pytest.raises(Exception, match="move_to"):
        project_gate.check(ctx.files, ["admin.json"])                                                                              # the message now says how to move
    out = await app_edit._app_edit(ctx, {"path": "", "move_to": "pureplume"})
    assert out["status"] == "success" and "pass path='pureplume'" in out["next"]
    assert (tmp_path / "pureplume" / "app.model.json").exists() and (tmp_path / "pureplume" / "ui.android.json").exists()
    assert not (tmp_path / "app.model.json").exists() and not (tmp_path / "ui.android.json").exists() and (tmp_path / "pureplume" / "app.py").exists()
    many = await registry._read_file(ctx, {"paths": ["pureplume/app.py", "pureplume/app.model.json", "missing.txt"]})
    assert [bool(f.get("content")) for f in many["files"]] == [True, True, False] and "error" in many["files"][2]


async def _noop():
    return None
