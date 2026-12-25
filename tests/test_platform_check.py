"""The check the assistant runs before it says 'done': what will the owner really see after Update?"""
import json

from llm_agent import design_presets, designs, platform_check
from tests.test_design import ANDROID, CMS_ADMIN, SEED

INDEX = b'<div id="wb-app"></div><script src="__wb/render.js"></script>'
UI = {"theme": {"brand": "#2f6f4f"}, "pages": [
    {"id": "home", "title": "Home", "tab": True, "elements": [
        {"id": "hero", "type": "banner", "x": 4, "y": 10, "w": 92, "h": 140, "slides": [{"title": "Hi", "src": "https://x.example/a.jpg"}]},
        {"id": "menu", "type": "list", "x": 4, "y": 170, "w": 92, "source": "/__wb/content/dishes.json", "fields": {"title": "name", "price": "price", "image": "photo"}, "cols": 2, "limit": 4, "cardH": 150}]},
    {"id": "offers", "title": "Offers", "tab": True, "elements": [{"id": "t", "type": "text", "x": 5, "y": 10, "w": 90, "h": 40, "text": "Deals"}]}]}


def project(**over):
    files = {"index.html": INDEX, "admin.json": json.dumps(CMS_ADMIN).encode(), "content.seed.json": json.dumps({"dishes": [{"name": f"Dish {i}", "price": i} for i in range(12)]}).encode(),
             "ui.android.json": json.dumps(UI).encode(), "app.py": b"print(1)"}
    for k, v in over.items():
        if v is None:
            files.pop(k, None)
        else:
            files[k] = v if isinstance(v, bytes) else json.dumps(v).encode()
    return files


def test_a_sound_project_shows_what_it_promises():
    r = platform_check.check(project())
    assert r["applies"] and r["problems"] == [], r["problems"]
    assert r["will_show"]["starter_entries"] == {"dishes": 12} and r["will_show"]["pages"]["android"] == ["Home (tab)", "Offers (tab)"]
    assert "Update in Manage app" in r["will_show"]["when"]
    assert platform_check.check({"app.py": b"x"})["applies"] is False


def test_the_problems_that_made_the_assistant_claim_a_fix_that_did_nothing_are_caught():
    bad_collection = json.loads(json.dumps(CMS_ADMIN)); bad_collection["collections"].append({"name": "Bad Name", "fields": [{"key": "a"}]})
    assert any("IGNORED" in p and "Bad Name" in p for p in platform_check.check(project(**{"admin.json": bad_collection}))["problems"])
    assert any("EMPTY" in p for p in platform_check.check(project(**{"content.seed.json": None}))["problems"])
    assert any("never loaded" in p for p in platform_check.check(project(**{"content.seed.json": {"dishes": [{"name": "a"}] * 12, "dishes2": [{"name": "b"}]}}))["problems"])
    assert any("is not valid JSON" in p for p in platform_check.check(project(**{"ui.android.json": b"{nope"}))["problems"])
    # a page link to a page that is not there, a list reading a collection the platform does not keep, a field that does not exist
    ui = json.loads(json.dumps(UI)); ui["pages"][0]["elements"][0]["slides"][0]["link"] = "page:ghost"
    ui["pages"][0]["elements"][1]["fields"]["sub"] = "nothere"
    got = " ".join(platform_check.check(project(**{"ui.android.json": ui}))["problems"])
    assert "page 'ghost'" in got.replace("opens the page 'ghost'", "page 'ghost'") and "no such field" in got
    ui = json.loads(json.dumps(UI)); ui["pages"][0]["elements"][1]["source"] = "/__wb/content/menu.json"
    assert any("no collection 'menu'" in p for p in platform_check.check(project(**{"ui.android.json": ui}))["problems"])
    # the customer code never reads the content, the shell never loads the renderer
    no_read = {"ui.android.json": {"pages": [{"id": "home", "title": "Home", "elements": [{"id": "t", "type": "text", "text": "x"}]}]}}
    assert any("Nothing in the app reads 'dishes'" in p for p in platform_check.check(project(**no_read))["problems"])
    assert any("does not load the design renderer" in p for p in platform_check.check(project(**{"index.html": b"<h1>hi</h1>"}))["problems"])
    assert any("leading slash" in p for p in platform_check.check(project(**{"index.html": b'<script src="/__wb/render.js"></script>'}))["problems"])
    # an app-kept collection with no /admin-api routes
    app_kept = json.loads(json.dumps(CMS_ADMIN)); app_kept["collections"].append({"name": "orders", "fields": [{"key": "who", "type": "text"}]})
    assert any("orders" in p and "/admin-api" in p for p in platform_check.check(project(**{"admin.json": app_kept}))["problems"])
    assert not any("orders" in p for p in platform_check.check(project(**{"admin.json": app_kept, "app.py": b"@app.get('/admin-api/orders')"}))["problems"])


def test_design_notes_judge_the_data_not_the_empty_html():
    ui = json.loads(json.dumps(UI)); ui["theme"].update({"text": "#777777", "bg": "#888888"})
    ui["pages"][1]["elements"] = [{"id": "a", "type": "text", "x": 5, "y": 10, "w": 90, "h": 40, "text": "A"}, {"id": "b", "type": "text", "x": 5, "y": 20, "w": 90, "h": 40, "text": "B"}]
    ui["pages"].append({"id": "empty", "title": "Empty", "elements": []})
    notes = " ".join(platform_check.check(project(**{"ui.android.json": ui}))["design"])
    assert "hard to read" in notes and "overlap" in notes and "'empty' is empty" in notes
    assert platform_check.contrast("#000000", "#ffffff") > 20


async def test_a_new_project_file_replaces_the_stored_screens(env):
    store = env.orch.hosting.designs
    await store.seed("zz1", "android", json.dumps(ANDROID).encode())
    older = (await store.get("zz1", "android"))["draft"]
    older["pages"][0]["title"] = "Edited before owners lost the editor"           # an old owner edit must not block the assistant's and the Managers' screens
    await store.save("zz1", "android", older)
    newer = json.loads(json.dumps(ANDROID)); newer["pages"].append({"id": "gallery", "title": "Gallery", "tab": True, "elements": []})
    await store.seed("zz1", "android", json.dumps(newer).encode())
    got = await store.get("zz1", "android")
    assert [p["id"] for p in got["draft"]["pages"]] == ["shop", "offers", "gallery"] and got["draft"]["pages"][0]["title"] == "Shop"
    await store.publish("zz1")
    assert "gallery" in json.dumps(await store.published("zz1", "android")) and (await store.get("zz1", "android"))["pending"] is False


def test_every_new_app_gets_its_own_direction():
    seen = {(d["layout"]["name"], d["palette"]["name"]) for d in (design_presets.direction("food", seed=i) for i in range(40))}
    assert len(seen) > 12
    d = design_presets.direction("booking", seed=3)
    assert "booking" in d["layout"]["kinds"] or "any" in d["layout"]["kinds"]
    assert "Do NOT copy" in d["how_to_use"]
    assert designs.clean({"theme": {k: v for k, v in d["palette"].items() if k in ("brand", "bg", "text", "card")}, "pages": [{"id": "h", "elements": []}]})["theme"]["brand"] == d["palette"]["brand"]


async def test_check_build_judges_design_data_and_says_when_nothing_changed(tmp_path):
    from llm_agent.tools.file_manager import WorkspaceFiles
    from llm_agent.tools.registry import build_registry
    ws = WorkspaceFiles(str(tmp_path))
    files = project()
    files.update({"app.py": b"import os\nfrom flask import Flask\napp = Flask(__name__)\napp.run(host='0.0.0.0', port=int(os.environ['PORT']))\n", "requirements.txt": b"flask>=3.0,<4\n"})
    for n, b in files.items():
        ws.write(f"shop/{n}", b.decode())

    class Ctx:
        files = ws
    spec, ctx = build_registry()["check_build"], Ctx()
    r = await spec.handler(ctx, {"path": "shop", "platforms": ["android"]})
    assert r["ok"] is True, r["problems"]
    assert r["will_show"]["pages"]["android"] and not any("CSS" in d or "dark theme" in d for d in r["design"])      # the tiny index.html is not judged as a plain page
    assert "unchanged" not in r
    ws.write("shop/content.seed.json", "{}")                                                                           # break it: the owner would see an empty app
    first = await spec.handler(ctx, {"path": "shop"})
    assert first["ok"] is False and any("EMPTY" in p or "no starter" in p for p in first["problems"]) and "unchanged" not in first
    again = await spec.handler(ctx, {"path": "shop"})
    assert "did not fix them" in again["unchanged"]


def test_a_design_bound_to_a_backend_is_checked_against_the_backends_code():
    ui = json.loads(json.dumps(UI))
    ui["pages"][0]["elements"][1]["source"] = "/api/products"
    ui["pages"][0]["elements"][1].pop("filter", None)
    ui["pages"][1]["elements"][0]["events"] = [{"on": "tap", "do": [{"act": "call", "handler": "checkout"}]}]
    missing = platform_check.check(project(**{"ui.android.json": ui}))["problems"]
    assert any("/api/products" in p and "no code" in p for p in missing) and any("checkout" in p for p in missing)
    ok = platform_check.check(project(**{"ui.android.json": ui, "app.py": b"@app.get('/api/products')\n", "app.js": b"WB.handlers.checkout = (item) => fetch('/api/orders');"}))
    assert not any("/api/products" in p or "checkout" in p for p in ok["problems"]), ok["problems"]


def test_a_private_orders_list_needs_no_starter_entries_and_no_reader():
    admin = json.loads(json.dumps(CMS_ADMIN))
    admin["collections"].append({"name": "orders", "label": "Orders", "title": "customer", "store": "platform", "private": True, "fields": [{"key": "customer", "type": "text"}, {"key": "total", "type": "price"}]})
    r = platform_check.check(project(**{"admin.json": admin}))
    assert not any("orders" in p for p in r["problems"]), r["problems"]
