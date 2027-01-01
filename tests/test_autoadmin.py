"""The automatic admin: the platform builds the admin from the app's own SQLite and JSON data when the app wrote none (autoadmin.py)."""
import json
import sqlite3

import pytest

from llm_agent import autoadmin
from tests.test_admin_dashboard import master  # noqa: F401  (fixture)
from tests.test_apps import make_zip
from tests.test_appkit import b64


def seed(d):
    con = sqlite3.connect(d / "shop.db")
    con.execute("CREATE TABLE products (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price REAL, photo TEXT, available INTEGER DEFAULT 1, notes TEXT)")
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL, password_hash TEXT, api_token TEXT)")
    con.executemany("INSERT INTO products(name, price, photo) VALUES (?,?,?)", [("Tea", 3.5, "https://x/t.png"), ("Cake", 5, "")])
    con.execute("INSERT INTO users(email, password_hash, api_token) VALUES ('a@b.c', 'pbkdf2$secret', 'tok123')")
    con.commit()
    con.close()
    (d / "faq.json").write_text(json.dumps([{"id": 1, "question": "Open?", "answer": "9-5"}]))


def test_schema_finds_tables_files_and_hides_secrets(tmp_path):
    seed(tmp_path)
    sch = autoadmin.schema(str(tmp_path))
    names = {c["name"]: c for c in sch["collections"]}
    assert set(names) == {"products", "users", "faq"}
    types = {f["key"]: f["type"] for f in names["products"]["fields"]}
    assert types == {"name": "text", "price": "price", "photo": "image", "available": "toggle", "notes": "longtext"}
    assert names["products"]["title"] == "name" and names["products"]["fields"][0]["required"] is True
    assert [f["key"] for f in names["users"]["fields"]] == ["email"]            # password hash and token are never offered
    assert names["faq"]["store"] == "auto" and [f["key"] for f in names["faq"]["fields"]] == ["question", "answer"]


def test_crud_on_sqlite_and_secrets_never_leave(tmp_path):
    seed(tmp_path)
    d = str(tmp_path)
    st, out = autoadmin.handle(d, {"action": "list", "name": "products"})
    assert st == 200 and [i["name"] for i in out["items"]] == ["Cake", "Tea"] and out["items"][1]["available"] is True
    st, made = autoadmin.handle(d, {"action": "create", "name": "products", "data": {"name": "Scone", "price": "2.5", "available": False}})
    assert st == 201 and made["price"] == 2.5 and made["available"] is False
    st, up = autoadmin.handle(d, {"action": "update", "name": "products", "id": made["id"], "data": {"price": 3}})
    assert st == 200 and up["price"] == 3 and up["name"] == "Scone"
    assert autoadmin.handle(d, {"action": "delete", "name": "products", "id": made["id"]}) == (200, {"ok": True})
    assert autoadmin.handle(d, {"action": "delete", "name": "products", "id": made["id"]})[0] == 404
    st, users = autoadmin.handle(d, {"action": "list", "name": "users"})
    assert "pbkdf2" not in json.dumps(users) and "tok123" not in json.dumps(users)
    autoadmin.handle(d, {"action": "update", "name": "users", "id": "1", "data": {"email": "n@b.c", "password_hash": "HACK", "api_token": "x"}})
    row = sqlite3.connect(tmp_path / "shop.db").execute("SELECT email, password_hash, api_token FROM users").fetchone()
    assert row == ("n@b.c", "pbkdf2$secret", "tok123")                           # secrets cannot be changed through it either


def test_bad_input_is_refused_not_executed(tmp_path):
    seed(tmp_path)
    d = str(tmp_path)
    assert autoadmin.handle(d, {"action": "create", "name": "products", "data": {"price": 1}})[0] == 400          # name is required
    assert autoadmin.handle(d, {"action": "create", "name": "products", "data": {"name": "x", "price": "abc"}})[0] == 400
    assert autoadmin.handle(d, {"action": "list", "name": "products; DROP TABLE products"})[0] == 404
    assert autoadmin.handle(d, {"action": "update", "name": "products", "id": "1 OR 1=1", "data": {"name": "x"}})[0] == 404
    assert autoadmin.handle(d, {"action": "create", "name": "products", "data": {"name": "x", 'name"); DROP TABLE products;--': 1}})[0] == 201
    assert sqlite3.connect(tmp_path / "shop.db").execute("SELECT count(*) FROM products").fetchone()[0] == 3
    assert autoadmin.handle(d, {"action": "nope", "name": "products"})[0] == 405


def test_json_file_crud_keeps_the_file_shape(tmp_path):
    seed(tmp_path)
    d = str(tmp_path)
    st, made = autoadmin.handle(d, {"action": "create", "name": "faq", "data": {"question": "Wifi?", "answer": "Yes"}})
    assert st == 201
    rows = json.loads((tmp_path / "faq.json").read_text())
    assert rows[1] == {"question": "Wifi?", "answer": "Yes", "id": 2}
    assert autoadmin.handle(d, {"action": "update", "name": "faq", "id": "0", "data": {"answer": "10-6"}})[1]["answer"] == "10-6"
    assert autoadmin.handle(d, {"action": "delete", "name": "faq", "id": "0"})[0] == 200 and len(json.loads((tmp_path / "faq.json").read_text())) == 1


def test_empty_data_folder_gives_an_empty_dashboard(tmp_path):
    assert autoadmin.schema(str(tmp_path)) == {"title": "", "collections": [], "notes": []}


def test_wants_auto_only_when_the_app_wrote_no_admin():
    from llm_agent.hosting import HostingManager as Hosting
    assert Hosting.wants_auto({"app.py": b"print(1)"}) is True
    assert Hosting.wants_auto({"app.py": b"@app.get('/admin-api/x')"}) is False
    assert Hosting.wants_auto({"index.html": b"<p>x</p>"}) is False                 # no Python backend


def test_an_app_that_only_mentions_admin_still_gets_the_automatic_admin():
    """A role called "admin" or /api/admin/orders routes are not an admin dashboard: the platform must still build one."""
    from llm_agent.hosting import HostingManager as Hosting
    shop = b"""@app.get('/api/admin/orders')\ndef orders(): ...\nrole = 'admin'\n@app.route('/api/products')\ndef p(): ..."""
    assert Hosting.wants_auto({"app.py": shop}) is True
    assert Hosting.wants_auto({"app.py": b"@app.route('/admin')\ndef a(): ..."}) is False        # a real /admin page: the app's own
    assert Hosting.wants_auto({"app.py": b"@app.route('/admin/')\ndef a(): ..."}) is False
    assert Hosting.wants_auto({"app.py": b"print(1)", "admin.json": b"{}"}) is False              # declared admin.json
    assert Hosting.defines_admin({"app.py": b'if self.path == "/admin":\n    pass'}) is True           # a raw HTTP handler
    assert Hosting.defines_admin({"app.py": b'if self.path.startswith("/admin/api"):\n    pass'}) is True
    assert Hosting.defines_admin({"app.py": b'if path.startswith("/api/admin/orders"):\n    pass'}) is False
    assert Hosting.defines_admin({"server.js": b"app.use('/admin', router)"}) is True
    assert Hosting.defines_admin({"urls.py": b"path('admin/', admin.site.urls)"}) is True


APP = '''import os, sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
db = sqlite3.connect(os.path.join(os.environ["DATA_DIR"], "shop.db"))
db.execute("CREATE TABLE IF NOT EXISTS products (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price REAL)")
if not db.execute("SELECT 1 FROM products").fetchone():
    db.execute("INSERT INTO products(name, price) VALUES ('Tea', 3)")
db.commit()
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        b = b"ok"
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
'''


async def test_owner_gets_an_admin_for_an_app_that_wrote_none(env, master, monkeypatch):
    monkeypatch.setenv("HOSTING_ALLOW_ROOT_PROCESS", "1")
    env.settings.update({"hosting_runtime": "process"})
    owner, visitor = await env.signup("autoadm"), await env.new_client()
    project = {"app.py": APP, "run.json": json.dumps({"start": "python3 app.py"})}
    app = (await owner.post("/api/apps/create", json={"name": "Auto Tea", "version": "1.0.0", "project": b64(make_zip(project))})).json()
    aid, auth = app["app_id"], {"X-App-Id": app["app_id"], "X-App-Password": app["password"]}
    assert (await owner.post("/api/apps/manage/hosting/action", headers=auth, json={"action": "deploy"})).status_code == 200
    try:
        opened = (await owner.post("/api/apps/manage/admin-session", headers=auth)).json()
        assert opened["dashboard"] is True
        base = "/" + opened["url"].split("/", 3)[3].rstrip("/")
        sch = (await visitor.get(base + "/schema")).json()
        assert [c["name"] for c in sch["collections"]] == ["products"]
        assert (await visitor.get(base + "/api/products")).json()["items"][0]["name"] == "Tea"
        made = (await visitor.post(base + "/api/products", json={"name": "Cake", "price": 5})).json()
        assert made["id"] and (await visitor.put(base + f"/api/products/{made['id']}", json={"price": 6})).json()["price"] == 6
        assert (await visitor.delete(base + f"/api/products/{made['id']}")).json() == {"ok": True}
        assert (await visitor.get(base + "/api/ghost")).status_code == 404
        assert (await visitor.post(base + "/api/products", json={"price": 1})).status_code == 400
        forged = base.rsplit("/", 1)[0] + "/" + base.rsplit("/", 1)[1][:-3] + "abc"
        assert (await visitor.get(forged + "/api/products")).status_code == 403
        assert (await visitor.get(f"/live/{aid}/wb_autoadmin.py")).status_code in (200, 403, 404)
    finally:
        await env.orch.hosting.stop_all()
        await env.orch.hosting.remove(aid)


def test_users_table_is_recognised_with_dropdowns_and_date(tmp_path):
    con = sqlite3.connect(tmp_path / "app.db")
    con.execute("CREATE TABLE coupons (id INTEGER PRIMARY KEY, code TEXT NOT NULL, percent_off INTEGER, active INTEGER DEFAULT 1)")
    con.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT, password_hash TEXT, role TEXT DEFAULT 'user', plan TEXT DEFAULT 'free', plan_until TEXT, blocked INTEGER DEFAULT 0)")
    con.executemany("INSERT INTO users(email, name, password_hash, role, plan) VALUES (?,?,?,?,?)", [("a@x.com", "Asha", "h1", "user", "gold"), ("b@x.com", "Bo", "h2", "staff", "free")])
    con.commit()
    con.close()
    sch = autoadmin.schema(str(tmp_path))
    first = sch["collections"][0]
    assert first["name"] == "users" and first["label"] == "Users" and first["kind"] == "users"       # people before coupons
    f = {x["key"]: x for x in first["fields"]}
    assert f["role"]["type"] == "select" and {"user", "staff", "admin"} <= set(f["role"]["options"])
    assert f["plan"]["type"] == "select" and "gold" in f["plan"]["options"] and "premium" in f["plan"]["options"]   # existing values are kept as choices
    assert f["plan_until"]["type"] == "date" and f["blocked"]["type"] == "toggle" and "password_hash" not in f
    assert first["title"] == "email" or first["title"] == "name"
    assert "kind" not in sch["collections"][1]
    d = str(tmp_path)
    st, out = autoadmin.handle(d, {"action": "update", "name": "users", "id": "1", "data": {"role": "staff", "plan": "premium", "plan_until": "2027-01-31", "blocked": True}})
    assert st == 200 and out["plan"] == "premium" and out["plan_until"] == "2027-01-31" and out["blocked"] is True
    row = sqlite3.connect(tmp_path / "app.db").execute("SELECT role, plan, plan_until, blocked, password_hash FROM users WHERE id=1").fetchone()
    assert row == ("staff", "premium", "2027-01-31", 1, "h1")                                         # promoted and granted; the hash is untouched


# ---- found by testing a real salon-booking app (GlowBook) in a browser -----------------------------------------

def salon(d):
    con = sqlite3.connect(d / "salon.db")
    con.executescript("""
    CREATE TABLE services (id INTEGER PRIMARY KEY, name TEXT NOT NULL, sessions_included INTEGER NOT NULL);
    CREATE TABLE staff (id INTEGER PRIMARY KEY, name TEXT NOT NULL, bio TEXT, portrait BLOB);
    CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, email TEXT, password_hash TEXT NOT NULL, role TEXT DEFAULT 'customer');
    CREATE TABLE bookings (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
        service_id INTEGER NOT NULL REFERENCES services(id), status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done')), notes TEXT);
    CREATE TABLE hours (day TEXT PRIMARY KEY, open_time TEXT) WITHOUT ROWID;
    CREATE TABLE pairs (a TEXT, b TEXT, PRIMARY KEY (a, b)) WITHOUT ROWID;
    INSERT INTO services VALUES (1,'Gel manicure',1),(2,'Haircut',1);
    INSERT INTO staff VALUES (1,'Aarav','old bio',x'0102030405');
    INSERT INTO customers VALUES (1,'Dev','d@x.y','hash','customer');
    INSERT INTO bookings(customer_id, service_id, notes) VALUES (1,1,'a'),(1,1,'b');
    INSERT INTO hours VALUES ('Mon','09:00');
    """)
    con.commit()
    con.close()


def test_secret_detection_is_by_word_not_by_substring():
    for hidden in ("password_hash", "apiKey", "secret", "session_token", "card_number", "refresh_tokens", "totp_secret"):
        assert autoadmin.is_hidden(hidden), hidden
    for shown in ("sessions_included", "hashtag", "passenger", "footprint", "keyword", "card_type", "plan"):
        assert not autoadmin.is_hidden(shown), shown


def test_editing_one_field_never_touches_pictures_or_other_columns(tmp_path):
    salon(tmp_path)
    d = str(tmp_path)
    sch = {c["name"]: c for c in autoadmin.schema(d)["collections"]}
    assert "portrait" not in [f["key"] for f in sch["staff"]["fields"]]
    st, out = autoadmin.handle(d, {"action": "update", "name": "staff", "id": "1", "data": {"name": "Aarav", "bio": "new bio"}})
    assert st == 200 and out["bio"] == "new bio"
    assert sqlite3.connect(tmp_path / "salon.db").execute("SELECT portrait FROM staff WHERE id=1").fetchone()[0] == bytes([1, 2, 3, 4, 5])


def test_blank_boxes_use_the_database_defaults_and_required_ones_say_so(tmp_path):
    salon(tmp_path)
    d = str(tmp_path)
    st, out = autoadmin.handle(d, {"action": "create", "name": "bookings", "data": {"customer_id": "1", "service_id": "2", "status": "", "notes": ""}})
    assert st == 201 and out["status"] == "pending"
    st, out = autoadmin.handle(d, {"action": "create", "name": "services", "data": {"name": "Facial"}})
    assert st == 400 and out["error"] == "Sessions included is required."          # plain words, not "NOT NULL constraint failed"
    st, out = autoadmin.handle(d, {"action": "create", "name": "services", "data": {"name": "Facial", "sessions_included": "3"}})
    assert st == 201 and out["sessions_included"] == 3


def test_a_table_that_needs_a_protected_column_cannot_be_added_to_here(tmp_path):
    salon(tmp_path)
    st, out = autoadmin.handle(str(tmp_path), {"action": "create", "name": "customers", "data": {"name": "X", "email": "x@y.z"}})
    assert st == 400 and "password hash" in out["error"] and "from the app itself" in out["error"]


def test_the_apps_own_links_between_tables_are_enforced(tmp_path):
    salon(tmp_path)
    d = str(tmp_path)
    st, out = autoadmin.handle(d, {"action": "delete", "name": "services", "id": "1"})
    assert st == 400 and "still used by 2 bookings" in out["error"]
    st, out = autoadmin.handle(d, {"action": "create", "name": "bookings", "data": {"customer_id": "1", "service_id": "99"}})
    assert st == 400 and "does not exist" in out["error"]
    st, _ = autoadmin.handle(d, {"action": "delete", "name": "customers", "id": "1"})            # ON DELETE CASCADE is honoured
    assert st == 200 and sqlite3.connect(tmp_path / "salon.db").execute("SELECT COUNT(*) FROM bookings").fetchone()[0] == 0


def test_link_columns_become_dropdowns_with_names_not_numbers(tmp_path):
    salon(tmp_path)
    b = {c["name"]: c for c in autoadmin.schema(str(tmp_path))["collections"]}["bookings"]
    f = {x["key"]: x for x in b["fields"]}
    assert f["service_id"]["label"] == "Service" and f["service_id"]["type"] == "select"
    assert {"value": "1", "label": "Gel manicure"} in f["service_id"]["options"]
    assert f["status"]["type"] == "select" and f["status"]["options"] == ["pending", "done"]        # from the table's CHECK rule
    assert b["title"] == "customer_id"                                                                # a card is titled by the customer's name, not a bare number


def test_big_tables_are_paged_and_searchable_on_the_server(tmp_path):
    con = sqlite3.connect(tmp_path / "log.db")
    con.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY, action TEXT)")
    con.executemany("INSERT INTO audit_log(action) VALUES (?)", [(("login" if i % 3 == 0 else "view") + str(i),) for i in range(1200)])
    con.commit()
    con.close()
    d = str(tmp_path)
    st, out = autoadmin.handle(d, {"action": "list", "name": "audit_log"})
    assert len(out["items"]) == 500 and out["total"] == 1200
    st, out = autoadmin.handle(d, {"action": "list", "name": "audit_log", "offset": 1000})
    assert len(out["items"]) == 200 and out["offset"] == 1000
    st, out = autoadmin.handle(d, {"action": "list", "name": "audit_log", "q": "login11"})
    assert out["total"] == len([i for i in range(1200) if i % 3 == 0 and ("login" + str(i)).startswith("login11")])


def test_without_rowid_tables_are_shown_and_unsupported_ones_are_explained(tmp_path):
    salon(tmp_path)
    d = str(tmp_path)
    sch = autoadmin.schema(d)
    assert "hours" in {c["name"] for c in sch["collections"]} and "pairs" not in {c["name"] for c in sch["collections"]}
    assert any("Pairs" in n for n in sch["notes"])
    st, out = autoadmin.handle(d, {"action": "list", "name": "hours"})
    assert out["items"][0]["day"] == "Mon"
    rid = out["items"][0]["id"]
    st, out = autoadmin.handle(d, {"action": "update", "name": "hours", "id": rid, "data": {"open_time": "08:00"}})
    assert st == 200 and out["open_time"] == "08:00"
    st, out = autoadmin.handle(d, {"action": "create", "name": "hours", "data": {"day": "Mon", "open_time": "1"}})
    assert st == 400 and "already used" in out["error"]


def test_json_files_keep_nested_values_and_real_booleans(tmp_path):
    (tmp_path / "items.json").write_text(json.dumps([{"id": 1, "name": "A", "tags": ["x", "y"], "meta": {"k": 1}, "on": True, "n": 3}]))
    d = str(tmp_path)
    keys = [f["key"] for f in {c["name"]: c for c in autoadmin.schema(d)["collections"]}["items"]["fields"]]
    assert "tags" not in keys and "meta" not in keys and "on" in keys
    autoadmin.handle(d, {"action": "update", "name": "items", "id": "0", "data": {"name": "B", "on": False, "n": "7"}})
    row = json.loads((tmp_path / "items.json").read_text())[0]
    assert row["tags"] == ["x", "y"] and row["meta"] == {"k": 1} and row["on"] is False and row["n"] == 7
