"""Manage app > Hosting > Environment variables: the list of what the app needs, saving many at once, Save and deploy."""
import json

from tests.conftest import ADMIN_PASSWORD
from tests.test_appkit import b64
from tests.test_apps import make_zip
from tests.test_hosting import master  # noqa: F401  (fixture)

SERVER = '''import os
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = (os.environ.get("GREETING", "unset") + "|" + os.environ.get("EXTRA", "unset")).encode()
        self.send_response(200); self.send_header("Content-Type", "text/plain"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''
FILES = {"app.py": SERVER, "run.json": json.dumps({"start": "python3 app.py"}), ".env.example": "# demo\nGREETING=hello\nEXTRA=\nPORT=1\nDATABASE_URL=postgres://x\n"}


async def test_environment_variables_flow(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("envowner"), await env.new_client()
    app = (await owner.post("/api/apps/create", json={"name": "Env Tea", "version": "1.0.0", "project": b64(make_zip(FILES))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    base = "/api/apps/manage/hosting"
    try:
        # what the project asks for: its .env.example, without system names or the database address (that has its own box)
        need = (await owner.post(f"{base}/env", headers=auth)).json()
        assert [n["name"] for n in need["needed"]] == ["EXTRA", "GREETING"]
        assert {n["name"]: n["example"] for n in need["needed"]}["GREETING"] == "hello"
        assert "DATABASE_URL" in need["managed"]

        # everything is checked before anything is saved
        bad = await owner.post(f"{base}/env/save", headers=auth, json={"set": {"GREETING": "hi", "bad name": "x"}})
        assert bad.status_code == 400
        assert (await owner.post(f"{base}", headers=auth)).json()["secrets"] == []
        assert (await owner.post(f"{base}/env/save", headers=auth, json={"set": {"PORT": "1"}})).status_code == 400
        db = await owner.post(f"{base}/env/save", headers=auth, json={"set": {"DATABASE_URL": "postgres://u:p@h/d"}})
        assert db.status_code == 400 and "Database connection" in db.json()["error"]
        assert (await owner.post(f"{base}/env/save", headers=auth, json={"set": {"GREETING": "hi"}})).status_code == 200      # saved only: not deployed

        # Save and deploy: the running app gets the values
        done = await owner.post(f"{base}/env/save", headers=auth, json={"set": {"GREETING": "namaste", "EXTRA": "more"}, "deploy": True})
        assert done.status_code == 200, done.text
        out = done.json()
        assert out["deployed"] is True and out["deploy_error"] == "" and out["saved"] == ["EXTRA", "GREETING"]
        assert (await visitor.get(f"/live/{aid}/")).text == "namaste|more"
        assert "namaste" not in done.text and "more" not in json.dumps(out["secrets"])      # values never come back

        # replace one, remove one
        again = await owner.post(f"{base}/env/save", headers=auth, json={"set": {"GREETING": "hello again"}, "remove": ["EXTRA"], "deploy": True})
        assert again.json()["removed"] == ["EXTRA"]
        assert (await visitor.get(f"/live/{aid}/")).text == "hello again|unset"

        # wrong App ID or password, and a stranger, get nothing
        assert (await owner.post(f"{base}/env/save", headers={**auth, "X-App-Password": "nope"}, json={"set": {"A": "1"}})).status_code == 401
        assert (await visitor.post(f"{base}/env", headers=auth)).status_code in (401, 403)

        # no master key on the server: a clear message, nothing saved
        monkeypatch.delenv("SECRETS_MASTER_KEY")
        nokey = await owner.post(f"{base}/env/save", headers=auth, json={"set": {"NEWONE": "x"}})
        assert nokey.status_code == 503 and "SECRETS_MASTER_KEY" in nokey.json()["error"]
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)


async def test_master_key_helper_is_admin_only(env, monkeypatch):
    monkeypatch.delenv("SECRETS_MASTER_KEY", raising=False)
    user, stranger = await env.signup("keyuser"), await env.new_client()
    assert (await stranger.post("/api/admin/secret-key")).status_code in (401, 403)
    assert (await user.post("/api/admin/secret-key")).status_code == 403
    admin = await env.new_client()
    assert (await admin.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})).status_code == 200
    r = (await admin.post("/api/admin/secret-key")).json()
    assert r["configured"] is False and "SECRETS_MASTER_KEY" in r["problem"] and len(r["key"]) == 43
    assert r["key"] != (await admin.post("/api/admin/secret-key")).json()["key"]          # a new one each time, never stored
    monkeypatch.setenv("SECRETS_MASTER_KEY", r["key"] + "=")
    assert (await admin.post("/api/admin/secret-key")).json()["configured"] is True
