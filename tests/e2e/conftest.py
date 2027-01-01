"""Real-browser tests: the whole system runs as a real server (with the fake model) and Chromium clicks through it.

They skip themselves when Chromium (Playwright) is not installed, so the normal test run never fails on a machine without it.
Run only these:  python -m pytest tests/e2e -q
"""
import base64
import io
import json
import os
import socket
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
ADMIN_PASSWORD = "admin-pass-123"


def _chromium_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch().close()
        return True
    except Exception:
        return False


def pytest_collection_modifyitems(config, items):
    if not any("e2e" in str(i.fspath) for i in items):
        return
    if not _chromium_ok():
        skip = pytest.mark.skip(reason="Chromium (Playwright) is not installed here")
        for i in items:
            if "e2e" in str(i.fspath):
                i.add_marker(skip)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    """A real server on a free port, a fake model behind it, a clean data folder. Only these two processes are started and stopped."""
    d = tmp_path_factory.mktemp("e2e")
    fake_port, port = _free_port(), _free_port()
    fake = subprocess.Popen([sys.executable, "-c", f"import uvicorn;from tests.fake_llm import make_fake_app;uvicorn.run(make_fake_app(), host='127.0.0.1', port={fake_port}, log_level='warning')"],
                            cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env = {**os.environ, "OPENAI_BASE_URL": f"http://127.0.0.1:{fake_port}/v1", "OPENAI_MODEL": "fake-model", "ADMIN_PASSWORD": ADMIN_PASSWORD,
           "CONFIG_PATH": str(d / "config.json"), "DATA_DIR": str(d / "data"), "WORKSPACE_DIR": str(d / "ws"), "PORT": str(port), "HOST": "127.0.0.1",
           "HOSTING_ALLOW_ROOT_PROCESS": "1", "HOSTING_RUNTIME": "process", "TRUSTED_PROXY_HOPS": "0",
           "SECRETS_MASTER_KEY": subprocess.run([sys.executable, "-m", "llm_agent.vault"], cwd=ROOT, capture_output=True, text=True).stdout.strip().split("=")[-1]}
    log = open(d / "server.log", "w")
    srv = subprocess.Popen([sys.executable, "server.py"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                if httpx.get(url + "/api/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if srv.poll() is not None:
                raise RuntimeError("the test server did not start:\n" + (d / "server.log").read_text()[-1500:])
            time.sleep(0.25)
        else:
            raise RuntimeError("the test server did not answer in time")
        yield url
    finally:
        for p in (srv, fake):
            p.terminate()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()
        log.close()


@pytest.fixture(scope="session")
def data_dir(server, tmp_path_factory):
    return tmp_path_factory.getbasetemp() / "e2e0" / "data"


@pytest.fixture(scope="module")
def browser():
    """Closed at the end of each test file: Playwright's sync driver must not stay open while the async tests of the rest of the suite run."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Page:
    """A browser page that remembers every error the page itself reports."""
    def __init__(self, page):
        self.page, self.errors = page, []
        page.on("pageerror", lambda e: self.errors.append("pageerror: " + str(e)))
        page.on("console", lambda m: self.errors.append("console: " + m.text) if m.type == "error" else None)

    def __getattr__(self, name):
        return getattr(self.page, name)

    def stray(self):
        """Text that is a programming accident on screen."""
        return [t for t in self.page.inner_text("body").split("\n") if t.strip() in ("null", "undefined", "NaN", "[object Object]")]

    def hscroll(self):
        return self.page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")


@pytest.fixture
def make_page(browser):
    ctxs = []

    def make(width=1280, height=850):
        ctx = browser.new_context(viewport={"width": width, "height": height})
        ctxs.append(ctx)
        return Page(ctx.new_page())
    yield make
    for c in ctxs:
        c.close()


def sign_in(pg, url, user, password):
    """Through the real sign-in screen. Creates the account first when it does not exist yet."""
    pg.goto(url + "/#/login")
    pg.wait_for_selector(".auth")
    if "Create account" in pg.inner_text(".auth-form button[type=submit]"):
        pg.click(".switch button")                                # the form opens in sign-up mode: switch to sign-in
    pg.fill("#au", user)
    pg.fill("#ap", password)
    pg.click(".auth-form button[type=submit]")
    pg.wait_for_selector(".home-avatar, .shell, .auth-error", timeout=8000)


def fill_sign_up(pg, user, password):
    """On the sign-in screen that is already open (for example, reached through the Build button)."""
    pg.wait_for_selector(".auth")
    if "Create account" not in pg.inner_text(".auth-form button[type=submit]"):
        pg.click(".switch button")
    pg.fill("#au", user)
    pg.fill("#ap", password)
    pg.click(".auth-form button[type=submit]")


def register(pg, url, user, password):
    pg.goto(url + "/#/login")
    pg.wait_for_selector(".auth")
    if "Create account" not in pg.inner_text(".auth-form button[type=submit]"):
        pg.click(".switch button")
    pg.fill("#au", user)
    pg.fill("#ap", password)
    pg.click(".auth-form button[type=submit]")
    pg.wait_for_selector(".shell, .home-avatar", timeout=8000)


def open_workbench(pg, url):
    """A signed-in person goes to the workbench by its own address (what a bookmark does)."""
    pg.goto(url + "/#/chat")
    pg.wait_for_selector(".shell", timeout=10000)


@pytest.fixture(scope="session")
def admin_api(server):
    c = httpx.Client(base_url=server, timeout=30)
    assert c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}).status_code == 200
    yield c
    c.close()


def make_zip(files: dict) -> str:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return base64.b64encode(b.getvalue()).decode()


SHOP_APP = '''import os, sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
D = os.environ.get("DATA_DIR", "data"); os.makedirs(D, exist_ok=True)
c = sqlite3.connect(D + "/shop.db")
c.executescript("""
CREATE TABLE IF NOT EXISTS categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY, name TEXT NOT NULL, price REAL, category_id INTEGER REFERENCES categories(id), notes TEXT);
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id), status TEXT NOT NULL DEFAULT 'new' CHECK (status IN ('new','shipped')));
""")
if not c.execute("SELECT COUNT(*) FROM products").fetchone()[0]:
    c.executescript("INSERT INTO categories VALUES (1,'Tea'),(2,'Cake'); INSERT INTO products VALUES (1,'Green tea',4.5,1,'fresh'),(2,'Cheesecake',6,2,''); INSERT INTO orders(product_id) VALUES (1);")
c.commit(); c.close()
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        b = b"<h1>Shop</h1>"; self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''


@pytest.fixture(scope="session")
def shop(server, admin_api):
    """A deployed app owned by a Pro user: {app_id, password, admin_url}."""
    c = httpx.Client(base_url=server, timeout=60)
    assert c.post("/api/auth/register", json={"username": "shopowner", "password": "password-123"}).status_code == 200
    assert admin_api.post("/api/admin/users/shopowner/plan", json={"plan": "pro"}).status_code == 200
    app = c.post("/api/apps/create", json={"name": "Corner Shop", "version": "1.0.0", "project": make_zip({"app.py": SHOP_APP, "run.json": json.dumps({"start": "python3 app.py"})})}).json()
    h = {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert c.post("/api/apps/manage/hosting/action", headers=h, json={"action": "deploy"}).status_code == 200
    adm = c.post("/api/apps/manage/admin-session", headers=h).json()
    return {"app_id": app["app_id"], "password": app["password"], "admin_url": adm["url"], "client": c, "headers": h}
