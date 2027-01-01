"""Real Chromium: managing a deployed app, and the admin dashboard the platform builds for it."""

from tests.e2e.conftest import open_workbench, sign_in


def open_manage(pg, server, shop):
    open_workbench(pg, server)
    pg.locator(".nav-item", has_text="Manage app").first.click()
    pg.fill("input >> nth=0", shop["app_id"])
    pg.fill("input >> nth=1", shop["password"])
    pg.locator("button", has_text="Open app").click()


def test_manage_app_shows_what_matters_and_nothing_removed(server, shop, make_page):
    pg = make_page()
    sign_in(pg, server, "shopowner", "password-123")
    open_manage(pg, server, shop)
    pg.wait_for_selector("button:has-text('Open admin')", timeout=15000)      # the hosting panel loads after the page
    body = pg.inner_text("body")
    for need in ("Update", "Hosting", "Change the app itself", "Open admin", "Backups", "Environment variables", "Database connection"):
        assert need in body, need
    for gone in ("Who is using it", "Look and message"):
        assert gone not in body, gone
    assert not pg.stray() and not pg.errors


def open_dashboard(pg, shop):
    pg.goto(shop["admin_url"])
    pg.wait_for_selector("#tabs button")


def test_dashboard_lists_every_table_with_names_not_numbers(server, shop, make_page):
    pg = make_page()
    open_dashboard(pg, shop)
    tabs = [t.strip() for t in pg.locator("#tabs button").all_inner_texts()]
    for want in ("Categories", "Products", "Orders"):
        assert any(want in t for t in tabs), (want, tabs)
    pg.locator("#tabs button", has_text="Orders").click()
    pg.wait_for_selector("#main .item")
    assert "Green tea" in pg.inner_text("#main .item")                 # the order card is named by its product, not by "1"
    pg.click("#main .bar .btn.primary")
    pg.wait_for_selector("#sheet .f")
    options = pg.eval_on_selector_all("#sheet .f:has(label:text-matches('^Product')) select option", "o=>o.map(x=>x.text)")
    assert "Green tea" in options and "Cheesecake" in options
    status = pg.eval_on_selector_all("#sheet .f:has(label:text-matches('^Status')) select option", "o=>o.map(x=>x.text)")
    assert "new" in status and "shipped" in status                      # from the table's own CHECK rule
    assert not pg.is_visible("#reviewbox")                              # nothing to hold back for review on an app that keeps its own data
    assert not pg.stray() and not pg.errors


def test_dashboard_add_edit_and_the_database_agrees(server, shop, data_dir, make_page):
    import sqlite3
    db = lambda sql, *a: sqlite3.connect(f"{data_dir}/hosting/{shop['app_id']}/data/shop.db").execute(sql, a).fetchall()
    pg = make_page()
    open_dashboard(pg, shop)
    pg.locator("#tabs button", has_text="Products").click()
    pg.wait_for_selector("#main .item")
    pg.click("#main .bar .btn.primary")
    pg.wait_for_selector("#sheet .f")
    pg.fill("#sheet .f:has(label:text-matches('^Name')) input", "Masala chai")
    pg.fill("#sheet .f:has(label:text-matches('^Price')) input", "3.25")
    pg.click("#sheet .btn.primary:has-text('Add')")
    pg.wait_for_selector("#toast:has-text('Added')")
    assert db("SELECT price FROM products WHERE name='Masala chai'") == [(3.25,)]
    pg.locator("#main .item b", has_text="Masala chai").click()
    pg.wait_for_selector("#sheet .f")
    pg.fill("#sheet .f:has(label:text-matches('^Notes')) textarea", "Our bestseller")
    pg.evaluate("document.getElementById('toast').style.display='none'")
    pg.click("#sheet .btn.primary:has-text('Save')")
    pg.wait_for_selector("#toast:has-text('Saved')")
    assert db("SELECT notes, price FROM products WHERE name='Masala chai'") == [("Our bestseller", 3.25)]
    assert not pg.errors


def test_dashboard_refuses_deleting_something_still_in_use_in_plain_words(server, shop, make_page):
    pg = make_page()
    pg.on("dialog", lambda d: d.accept())
    open_dashboard(pg, shop)
    pg.locator("#tabs button", has_text="Products").click()
    pg.wait_for_selector("#main .item")
    pg.locator("#main .item b", has_text="Green tea").click()
    pg.wait_for_selector("#sheet .f")
    pg.evaluate("document.getElementById('toast').style.display='none'")
    pg.click("#sheet .btn.danger")
    pg.wait_for_selector("#toast.bad")
    msg = pg.inner_text("#toast")
    assert "still used by 1 order" in msg and "constraint" not in msg.lower()
    pg.click("#sheet header button")
    assert pg.locator("#main .item b", has_text="Green tea").count() == 1


def test_dashboard_fits_a_phone(server, shop, make_page):
    pg = make_page(390, 800)
    open_dashboard(pg, shop)
    pg.wait_for_selector("#main .item")
    assert not pg.hscroll()



def test_environment_variables_are_saved_deployed_and_never_shown_back(server, shop, make_page):
    pg = make_page()
    sign_in(pg, server, "shopowner", "password-123")
    open_manage(pg, server, shop)
    pg.wait_for_selector("button:has-text('+ Add variable')", timeout=15000)
    pg.click("button:has-text('+ Add variable')")
    name = pg.locator("input[aria-label='Variable name']:not([readonly])").last
    name.fill("SHOP_GREETING")
    pg.locator("input[aria-label='Value of the new variable'], input[aria-label^='Value of']").last.fill("hello-secret-value")
    pg.click("button:has-text('Save and deploy')")
    pg.wait_for_selector("#toasts >> text=/saved|deployed/i", timeout=30000)
    toast_text = pg.inner_text("#toasts")
    pg.reload()
    open_manage(pg, server, shop)
    pg.wait_for_selector("button:has-text('+ Add variable')", timeout=15000)
    pg.wait_for_selector("input[aria-label='Variable name']", timeout=10000)
    names = pg.eval_on_selector_all("input[aria-label='Variable name']", "e=>e.map(x=>x.value)")
    assert "SHOP_GREETING" in names, (names, toast_text)                                  # the name comes back; the value does not
    assert "saved" in pg.eval_on_selector_all("input[aria-label^='Value of SHOP_GREETING']", "e=>e.map(x=>x.placeholder)")[0]
    assert "hello-secret-value" not in pg.content()                  # a saved value never comes back to the page


SIGNUP_APP = '''import os, sqlite3, urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
db = sqlite3.connect(os.path.join(os.environ.get("DATA_DIR", "."), "u.db"), check_same_thread=False)
db.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, email TEXT)"); db.commit()
PAGE = b"<!doctype html><title>Salon</title><h1>Salon</h1><form method=post action=signup><input name=email placeholder=Email><button>Create account</button></form>"
class H(BaseHTTPRequestHandler):
    def send(self, code, body, loc=None):
        self.send_response(code); self.send_header("Content-Type", "text/html")
        if loc: self.send_header("Location", loc)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        if self.path.startswith("/welcome"):
            n = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            return self.send(200, ("<h1>Welcome aboard</h1><p>%d member(s)</p>" % n).encode())
        self.send(200, PAGE)
    def do_POST(self):
        data = urllib.parse.parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
        db.execute("INSERT INTO users(email) VALUES (?)", (data.get("email", [""])[0],)); db.commit()
        self.send(303, b"", "welcome")
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''


def test_a_visitor_can_submit_a_form_in_the_preview_link(server, admin_api, make_page):
    """The bug from a real report: signing up through https://<site>/live/<app id>/ answered {"error":"Cross-site request blocked"}."""
    import json
    import httpx
    from tests.e2e.conftest import make_zip
    c = httpx.Client(base_url=server, timeout=60)
    assert c.post("/api/auth/register", json={"username": "formowner", "password": "password-123"}).status_code == 200
    assert admin_api.post("/api/admin/users/formowner/plan", json={"plan": "pro"}).status_code == 200
    app = c.post("/api/apps/create", json={"name": "Salon", "version": "1.0.0", "project": make_zip({"app.py": SIGNUP_APP, "run.json": json.dumps({"start": "python3 app.py"})})}).json()
    h = {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert c.post("/api/apps/manage/hosting/action", headers=h, json={"action": "deploy"}).status_code == 200
    pg = make_page(390, 800)                                    # a visitor on a phone, not signed in to anything
    pg.goto(f"{server}/live/{app['app_id']}/")
    pg.fill("input[name=email]", "asha@example.com")
    pg.click("button:has-text('Create account')")
    pg.wait_for_selector("h1:has-text('Welcome aboard')", timeout=15000)
    body = pg.inner_text("body")
    assert "1 member(s)" in body and "Cross-site" not in body and not pg.stray()
