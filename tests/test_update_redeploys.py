"""Update in Manage app: new backend files saved under "Change the app itself" are deployed by the same Update press."""
import json

from tests.test_appkit import b64
from tests.test_apps import make_zip
from tests.test_hosting import master  # noqa: F401  (fixture)

SERVER = '''import os
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"%s"
        self.send_response(200); self.send_header("Content-Type", "text/plain"); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''


def project(tag):
    return {"app.py": SERVER % tag, "run.json": json.dumps({"start": "python3 app.py"})}


async def test_update_deploys_new_backend_files(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("redeploy"), await env.new_client()
    app = (await owner.post("/api/apps/create", json={"name": "Redeploy Tea", "version": "1.0.0", "project": b64(make_zip(project("one")))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    try:
        ov = (await owner.post("/api/apps/manage/overview", headers=auth)).json()
        assert ov["files_changed"] is False                                           # not deployed yet: nothing to redeploy
        assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
        assert (await visitor.get(f"/live/{aid}/")).text == "one"
        assert (await owner.post("/api/apps/manage/overview", headers=auth)).json()["files_changed"] is False
        # the owner saves a new backend zip (for example the assistant added the admin): nothing is live yet
        up = await owner.post("/api/apps/manage/details", headers=auth, json={"version": "1.0.1", "project": b64(make_zip(project("two")))})
        assert up.status_code == 200, up.text
        assert (await visitor.get(f"/live/{aid}/")).text == "one"
        assert (await owner.post("/api/apps/manage/overview", headers=auth)).json()["files_changed"] is True
        # Update deploys the saved files, even with no content changes
        done = await owner.post("/api/apps/manage/publish", headers=auth)
        assert done.status_code == 200 and done.json()["redeployed"] is True, done.text
        assert (await visitor.get(f"/live/{aid}/")).text == "two"
        assert (await owner.post("/api/apps/manage/overview", headers=auth)).json()["files_changed"] is False
        # pressing it again with nothing new is refused as before
        again = await owner.post("/api/apps/manage/publish", headers=auth)
        assert again.status_code == 409
        # without the right App ID and password nothing is deployed
        assert (await owner.post("/api/apps/manage/publish", headers={**auth, "X-App-Password": "wrong"})).status_code == 401
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)
