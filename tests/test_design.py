"""Per-platform app designs: validated data, seeded by the assistant's files, edited as drafts by the owner, published for customers."""
import json

from llm_agent import designs
from tests.test_admin_dashboard import ADMIN, APP
from tests.test_appkit import b64
from tests.test_apps import make_zip
from tests.test_hosting import master  # noqa: F401  (fixture)

ANDROID = {"theme": {"brand": "#e23744"}, "pages": [
    {"id": "shop", "title": "Shop", "icon": "🛍", "tab": True, "top": {"title": "Shop"}, "elements": [
        {"id": "hero", "type": "banner", "x": 4, "y": 10, "w": 92, "h": 150, "slides": [{"title": "Sale", "button": "Go", "link": "page:offers"}]},
        {"id": "menu", "type": "list", "x": 4, "y": 180, "w": 92, "source": "/api/dishes", "fields": {"title": "name", "price": "price"}, "cols": 2, "limit": 5, "cardH": 150},
        {"id": "pop", "type": "coupon", "x": 10, "y": 0, "w": 50, "h": 40, "code": "HI10"}]},
    {"id": "offers", "title": "Offers", "tab": True, "elements": []}]}
WINDOWS = {"pages": [{"id": "shop", "title": "Shop", "tab": True, "elements": []}]}


def test_design_data_is_checked_and_nothing_unsafe_survives():
    d = designs.clean(json.dumps(ANDROID))
    menu = [e for e in d["pages"][0]["elements"] if e["id"] == "menu"][0]
    assert menu["h"] == 3 * 160 and menu["cols"] == 2                                  # a list's height follows from its settings
    evil = {"pages": [{"id": "p", "elements": [
        {"type": "image", "src": "javascript:alert(1)", "link": "javascript:alert(1)", "style": {"bg": "red; background:url(x)", "color": "#fff"}},
        {"type": "text", "x": 500, "y": -5, "w": 40, "text": "<img src=x onerror=alert(1)>"}, {"type": "script"}, {"type": "list", "source": "//evil.com/x"},
        {"type": "button", "link": "https://ok.example/a"}, {"type": "image", "src": "//evil.com/a.png"}]}]}
    els = designs.clean(evil)["pages"][0]["elements"]
    assert len(els) == 5 and els[0]["src"] == "" and els[0]["link"] == "" and "bg" not in els[0]["style"] and els[0]["style"]["color"] == "#fff"
    assert els[1]["x"] == 60 and els[1]["y"] == 0 and els[2]["source"] == "" and els[3]["link"] == "https://ok.example/a" and els[4]["src"] == ""
    assert designs.clean("nope") == {} and designs.clean({"pages": []}) == {} and designs.clean({"pages": [{"id": "Bad Id"}]}) == {}


def test_pages_on_only_one_platform_are_reported():
    a, w = designs.clean(ANDROID), designs.clean(WINDOWS)
    got = designs.warnings({"android": a, "windows": w})
    assert len(got) == 1 and "Offers" in got[0] and "Windows" in got[0]
    assert designs.warnings({"android": a, "windows": {}}) == []                        # an app for one platform only is not a mismatch


async def test_screens_come_from_the_project_and_owners_have_no_design_editor(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("looks"), await env.new_client()
    project = {"app.py": APP, "run.json": json.dumps({"start": "python3 app.py"}), "admin.json": json.dumps(ADMIN),
               "ui.android.json": json.dumps(ANDROID), "ui.windows.json": json.dumps(WINDOWS)}
    app = (await owner.post("/api/apps/create", json={"name": "Looks", "version": "1.0.0", "project": b64(make_zip(project))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    try:
        pub = await visitor.get(f"/design/{aid}/android.json")                           # seeded designs are live at once
        assert pub.status_code == 200 and pub.json()["pages"][0]["id"] == "shop" and pub.headers["access-control-allow-origin"] == "*"
        kit = await visitor.get(f"/live/{aid}/__wb/render.js")                           # the design kit is served at the app's own address
        assert kit.status_code == 200 and "WB.mount" in kit.text and kit.headers["content-type"].startswith("application/javascript")
        assert (await visitor.get(f"/live/{aid}/__wb/design/android.json")).json()["pages"][0]["id"] == "shop"
        assert (await visitor.get(f"/live/{aid}/__wb/design/ios.json")).status_code == 404
        assert (await visitor.get(f"/live/{aid}/__wb/../admin-api/dishes")).status_code in (403, 404)
        base = "/" + (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()["url"].split("/", 3)[3].rstrip("/")
        for method, path in (("get", "/design"), ("put", "/design/android"), ("post", "/design/ops")):             # owners do not edit screens any more
            assert (await getattr(visitor, method)(base + path)).status_code in (404, 405)
        # a new version of the project replaces the screens (the Managers' design and the assistant own them)
        project["ui.android.json"] = json.dumps({"pages": [{"id": "other", "title": "Other", "elements": [{"id": "t", "type": "text", "text": "Fresh"}]}]})
        await env.orch.hosting.designs.seed(aid, "android", project["ui.android.json"].encode())
        await env.orch.hosting.designs.publish(aid)
        assert (await visitor.get(f"/design/{aid}/android.json")).json()["pages"][0]["id"] == "other"
        assert (await visitor.get(f"/design/{aid}/ios.json")).status_code == 404
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)
    assert (await visitor.get(f"/design/{aid}/android.json")).status_code == 404            # removed with the app


CMS_ADMIN = {"title": "Tea admin", "collections": [
    {"name": "dishes", "label": "Dishes", "title": "name", "store": "platform", "fields": [
        {"key": "name", "type": "text", "required": True}, {"key": "price", "type": "price"}, {"key": "veg", "type": "toggle"}, {"key": "kind", "type": "select", "options": ["Hot", "Cold"]}, {"key": "photo", "type": "image"}]}]}
SEED = {"dishes": [{"name": "Masala chai", "price": 30, "veg": True, "kind": "Hot"}, {"name": "Cold coffee", "price": "60", "kind": "Cold", "photo": "javascript:x"}, {"price": 5}]}


async def test_platform_keeps_the_content_so_starter_and_edits_reach_customers(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("cms"), await env.new_client()
    project = {"app.py": APP, "run.json": json.dumps({"start": "python3 app.py"}), "admin.json": json.dumps(CMS_ADMIN), "content.seed.json": json.dumps(SEED)}
    app = (await owner.post("/api/apps/create", json={"name": "Cms", "version": "1.0.0", "project": b64(make_zip(project))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    await env.orch.hosting.stop_all()
    try:
        pub = (await visitor.get(f"/live/{aid}/__wb/content/dishes.json")).json()["items"]            # starter content is public at once, even with the app stopped
        assert [i["name"] for i in pub] == ["Masala chai", "Cold coffee"] and "sample" not in pub[0] and pub[1]["photo"] == ""
        assert (await visitor.get(f"/live/{aid}/__wb/content/secrets.json")).status_code == 404
        opened = (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()
        assert opened["dashboard"] is True
        base = "/" + opened["url"].split("/", 3)[3].rstrip("/")
        assert (await visitor.get(base + "/schema")).json()["review"] is False                               # live at once is the default
        assert (await visitor.put(base + "/settings", json={"review": True})).status_code == 200
        mine = (await visitor.get(base + "/api/dishes")).json()["items"]
        assert len(mine) == 2 and mine[0]["sample"] is True
        made = await visitor.post(base + "/api/dishes", json={"name": "Brownie", "price": "88.5", "veg": True, "kind": "Hot"})
        assert made.status_code == 201 and made.json()["price"] == 88.5
        assert (await visitor.post(base + "/api/dishes", json={"price": 1})).status_code == 400            # required field
        assert (await visitor.post(base + "/api/dishes", json={"name": "x", "kind": "Lukewarm"})).status_code == 400
        assert (await visitor.post(base + "/api/dishes", json={"name": "x", "photo": "javascript:alert(1)"})).status_code == 400
        edited = await visitor.put(base + f"/api/dishes/{mine[0]['id']}", json={**mine[0], "name": "Special chai", "sample": False})
        assert edited.json()["name"] == "Special chai" and "sample" not in edited.json()
        assert (await visitor.delete(base + f"/api/dishes/{mine[1]['id']}")).json() == {"ok": True}
        names = lambda r: [i["name"] for i in r.json()["items"]]
        assert names(await visitor.get(f"/live/{aid}/__wb/content/dishes.json")) == ["Masala chai", "Cold coffee"]      # nothing changes for customers before Publish
        assert (await visitor.get(base + "/api/_publish")).json()["pending"] is True
        assert (await visitor.post(base + "/api/_publish")).json()["ok"] is True
        assert names(await visitor.get(f"/live/{aid}/__wb/content/dishes.json")) == ["Brownie", "Special chai"]
        assert (await visitor.get(base + "/api/_publish")).json()["pending"] is False
        again = await env.orch.hosting.content.seed(aid, await env.orch.hosting.admin_schema(aid), json.dumps(SEED).encode())      # a new version never brings deleted samples back
        assert names(await visitor.get(f"/live/{aid}/__wb/content/dishes.json")) == ["Brownie", "Special chai"] and again is None
        assert (await visitor.get(f"/live/{aid}/admin-api/dishes")).status_code == 403
    finally:
        await env.orch.hosting.remove(aid)
    assert (await visitor.get(f"/live/{aid}/__wb/content/dishes.json")).status_code in (404, 503)


async def test_saving_is_live_at_once_by_default_and_review_mode_is_the_owners_choice(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("live"), await env.new_client()
    project = {"app.py": APP, "run.json": json.dumps({"start": "python3 app.py"}), "admin.json": json.dumps(CMS_ADMIN), "content.seed.json": json.dumps(SEED),
               "ui.android.json": json.dumps(ANDROID)}
    app = (await owner.post("/api/apps/create", json={"name": "Live", "version": "1.0.0", "project": b64(make_zip(project))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    try:
        base = "/" + (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()["url"].split("/", 3)[3].rstrip("/")
        names = lambda r: [i["name"] for i in r.json()["items"]]
        await visitor.post(base + "/api/dishes", json={"name": "Brownie", "price": 9})
        assert "Brownie" in names(await visitor.get(f"/live/{aid}/__wb/content/dishes.json"))               # no Publish needed
        assert (await visitor.get(base + "/api/_publish")).json()["pending"] is False
        # review mode: changes wait for Publish
        await visitor.put(base + "/settings", json={"review": True})
        await visitor.post(base + "/api/dishes", json={"name": "Waffle", "price": 7})
        assert "Waffle" not in names(await visitor.get(f"/live/{aid}/__wb/content/dishes.json"))
        # switching review off releases what is waiting
        await visitor.put(base + "/settings", json={"review": False})
        assert "Waffle" in names(await visitor.get(f"/live/{aid}/__wb/content/dishes.json"))
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)


ORDERS_ADMIN = {"title": "Shop admin", "collections": [
    CMS_ADMIN["collections"][0],
    {"name": "orders", "label": "Orders", "title": "customer", "store": "platform", "private": True, "fields": [
        {"key": "customer", "type": "text", "required": True}, {"key": "items", "type": "longtext"}, {"key": "total", "type": "price"},
        {"key": "status", "type": "select", "options": ["New", "Done"]}]}]}


async def test_customers_can_send_orders_only_into_private_lists(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("ord"), await env.new_client()
    project = {"app.py": APP, "run.json": json.dumps({"start": "python3 app.py"}), "admin.json": json.dumps(ORDERS_ADMIN), "content.seed.json": json.dumps(SEED)}
    app = (await owner.post("/api/apps/create", json={"name": "Ord", "version": "1.0.0", "project": b64(make_zip(project))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    try:
        url = f"/live/{aid}/__wb/order/orders"
        ok = await visitor.post(url, json={"customer": "Sam", "items": "2 x Tea", "total": 60, "status": "Done", "evil": "x"})
        assert ok.status_code == 200 and ok.json()["ok"] is True
        assert (await visitor.post(url, json={"items": "no name"})).status_code == 400                    # required field still applies
        assert (await visitor.post(f"/live/{aid}/__wb/order/dishes", json={"name": "Free tea"})).status_code == 404      # public lists take no customer entries
        assert (await visitor.post(f"/live/{aid}/__wb/order/nothing", json={})).status_code == 404
        assert (await visitor.get(f"/live/{aid}/__wb/content/orders.json")).status_code == 404            # orders are never shown to customers
        base = "/" + (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()["url"].split("/", 3)[3].rstrip("/")
        mine = (await owner.get(base + "/api/orders")).json()["items"]
        assert len(mine) == 1 and mine[0]["customer"] == "Sam" and mine[0]["status"] == "New" and "evil" not in mine[0]      # the customer cannot set the status
    finally:
        await env.orch.hosting.stop_all()
