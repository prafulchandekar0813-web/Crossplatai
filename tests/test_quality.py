"""Pictures for built apps (photo search and the drawn fallback) and the second-reviewer step."""
import json
from types import SimpleNamespace

import httpx
import pytest

from llm_agent import designs, photos, reviewer
from llm_agent.config import SystemConfig
from llm_agent.tools import app_edit


def test_drawn_picture_matches_the_subject_and_is_accepted_everywhere():
    assert photos.art("flat white coffee") == "art:☕:flat white coffee"
    assert photos.art("barber cutting hair").startswith("art:💇:")
    assert photos.art("something odd").startswith("art:✨:")
    assert photos.art("tea").startswith("art:🍵") and photos.art("barber").startswith("art:💇") and not photos.art("steak").startswith("art:🍵")      # whole words only ("bar" is not "barber")
    d = designs.clean({"pages": [{"id": "home", "elements": [{"id": "i", "type": "image", "src": photos.art("pizza margherita"), "w": 100, "h": 100}]}]})
    assert d["pages"][0]["elements"][0]["src"].startswith("art:🍕")


def _photos(provider="unsplash", key="k", handler=None):
    cfg = SystemConfig()
    cfg.photos.provider, cfg.photos.api_key = provider, key
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler or (lambda r: httpx.Response(500))))
    return photos.Photos(lambda: cfg, client=client)


async def test_without_a_key_the_assistant_gets_a_drawn_picture_and_is_told_so():
    r = await _photos(key="").search("flat white coffee")
    assert r["source"] == "drawn" and r["art"].startswith("art:☕") and "No photo service" in r["note"] and "photos" not in r


async def test_unsplash_results_carry_a_usable_address_and_the_credit():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["auth"] = str(req.url), req.headers["authorization"]
        return httpx.Response(200, json={"results": [{"urls": {"raw": "https://images.unsplash.com/photo-1?ixid=x"}, "alt_description": "a flat white", "user": {"name": "Ana"}, "links": {"html": "https://unsplash.com/p/1"}},
                                                    {"urls": {"raw": "http://insecure.example/x.jpg"}, "user": {}}]})
    r = await _photos(handler=handler).search("flat white coffee", 3)
    assert r["source"] == "unsplash" and len(r["photos"]) == 1                      # the plain-http one is dropped
    p = r["photos"][0]
    assert p["url"].startswith("https://images.unsplash.com/photo-1?ixid=x&w=900") and p["credit"] == "Photo by Ana on Unsplash"
    assert seen["auth"] == "Client-ID k" and "query=flat+white+coffee" in seen["url"] and r["art"].startswith("art:☕")


async def test_pexels_and_failures_never_block_the_build():
    ok = await _photos("pexels", handler=lambda r: httpx.Response(200, json={"photos": [{"src": {"large": "https://images.pexels.com/a.jpg"}, "photographer": "Bo", "alt": "tea", "url": "https://pexels.com/1"}]})).search("tea")
    assert ok["photos"][0]["credit"] == "Photo by Bo on Pexels"
    down = await _photos(handler=lambda r: httpx.Response(503)).search("tea")
    assert down["status"] == "success" and down["source"] == "drawn" and "did not answer" in down["note"]
    none = await _photos(handler=lambda r: httpx.Response(200, json={"results": []})).search("zzzz qqqq")
    assert none["source"] == "drawn" and "No photo matched" in none["note"]
    assert (await _photos().search("  "))["status"] == "error"


def test_review_answers_are_parsed_strictly():
    good = reviewer.parse('Sure! {"score": 6, "summary": "ok", "fixes": [{"where": "android home", "problem": "headline 12px", "fix": "set size 28", "severity": "high"}, {"problem": "x"}]}')
    assert good["score"] == 6 and good["verdict"] == "fix" and len(good["fixes"]) == 2 and good["fixes"][1]["severity"] == "medium"
    assert reviewer.parse('{"score": 9, "fixes": []}')["verdict"] == "pass"
    assert reviewer.parse('{"score": 9, "fixes": [{"problem": "a", "fix": "b", "severity": "high"}]}')["verdict"] == "fix"      # a high-severity fix is never a pass
    assert reviewer.parse("looks great!") == {} and reviewer.parse('{"score": "abc"}') == {}
    assert reviewer.parse('{"score": 99}')["score"] == 10


def test_reviewer_model_settings_fall_back_to_the_main_model():
    cfg = SystemConfig()
    cfg.openai.base_url, cfg.openai.model, cfg.openai.api_key = "https://a.example/v1", "main", "K1"
    assert cfg.review_openai.model == "main" and cfg.review_openai.api_key == "K1" and cfg.review_openai.temperature == 0.2
    cfg.review.base_url, cfg.review.model = "https://b.example/v1", "judge"
    assert cfg.review_openai.model == "judge" and cfg.review_openai.api_key == ""                 # another host never receives the main key
    cfg.review.base_url = "https://a.example/v1"
    assert cfg.review_openai.api_key == "K1"
    cfg.review.model = ""
    assert any("review.base_url and review.model" in p for p in cfg.problems())


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.sent = reply, []

    async def chat(self, messages, tools=None, **kw):
        self.sent.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(message={"content": self.reply})


def _ctx(llm, rounds=2, enabled=True, files=None):
    cfg = SystemConfig()
    cfg.review.enabled, cfg.review.max_rounds = enabled, rounds
    cfg.openai.base_url, cfg.openai.model = "https://a.example/v1", "m"
    ctx = SimpleNamespace(cfg=cfg, rc=SimpleNamespace(review_llm=llm, reviews=0), files=files)
    return ctx


async def test_app_review_runs_the_reviewer_and_limits_rounds(monkeypatch):
    from llm_agent import app_model
    model, _ = app_model.apply(app_model.new("Shop", "shop"), [{"op": "set_app", "platforms": ["android"]}, {"op": "add_section", "page": "home", "template": "hero", "title": "Welcome"}])

    async def state(ctx, path):
        return model, {}, False

    async def look(files):
        return {"available": True, "findings": ["android home: headline is 12px"]}
    monkeypatch.setattr(app_edit, "_state", state)
    monkeypatch.setattr(app_edit.app_look, "look", look)
    monkeypatch.setattr(app_edit, "_join", lambda *a: "x")
    ctx = _ctx(FakeLLM(json.dumps({"score": 5, "summary": "plain", "fixes": [{"where": "home", "problem": "headline 12px", "fix": "size 28", "severity": "high"}]})))
    ctx.files = SimpleNamespace(read=lambda p: (_ for _ in ()).throw(app_edit.WorkspaceError("none")))
    r = await app_edit._app_review(ctx, {"path": "shop"})
    assert r["status"] == "success" and r["score"] == 5 and r["verdict"] == "fix" and r["round"] == 1 and "measurements and the screen contents only" in r["based_on"]
    sent = ctx.rc.review_llm.sent[0]
    assert sent[0]["role"] == "system" and "headline is 12px" in sent[1]["content"] and "Welcome" in sent[1]["content"]     # the measurements and the screens' content reach the reviewer
    r2 = await app_edit._app_review(ctx, {"path": "shop"})
    assert r2["round"] == 2
    r3 = await app_edit._app_review(ctx, {"path": "shop"})
    assert r3["status"] == "error" and "limit" in r3["error"]


async def test_app_review_is_honest_when_it_cannot_run(monkeypatch):
    off = await app_edit._app_review(_ctx(FakeLLM("{}"), enabled=False), {})
    assert off["status"] == "error" and "turned off" in off["error"]
    from llm_agent import app_model
    model, _ = app_model.apply(app_model.new("Shop", "shop"), [{"op": "set_app", "platforms": ["android"]}])

    async def state(ctx, path):
        return model, {}, False

    async def look(files):
        return {"available": False, "findings": []}
    monkeypatch.setattr(app_edit, "_state", state)
    monkeypatch.setattr(app_edit.app_look, "look", look)
    for reply, text in ((RuntimeError("boom"), "did not answer"), ("no json here", "could not be read")):
        ctx = _ctx(FakeLLM(reply))
        ctx.files = SimpleNamespace(read=lambda p: (_ for _ in ()).throw(app_edit.WorkspaceError("none")))
        monkeypatch.setattr(app_edit, "_join", lambda *a: "x")
        r = await app_edit._app_review(ctx, {})
        assert r["status"] == "error" and text in r["error"] and "not independently reviewed" in r["error"]
        assert ctx.rc.reviews == (0 if isinstance(reply, Exception) else 1)                    # a review that never happened is not counted


async def test_quality_settings_save_and_keys_are_never_shown(env):
    a = await env.new_client()
    await a.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
    r = await a.put("/api/admin/config", json={"photos": {"provider": "unsplash", "api_key": "secret-photo-key"}, "review": {"enabled": True, "max_rounds": 3, "api_key": "secret-review-key"}})
    assert r.status_code == 200, r.text
    cfg = (await a.get("/api/admin/config")).json()["config"]
    assert cfg["photos"]["api_key_set"] is True and "api_key" not in cfg["photos"] and cfg["review"]["max_rounds"] == 3 and "secret" not in json.dumps(cfg)
    bad = await a.put("/api/admin/config", json={"photos": {"provider": "flickr"}})
    assert bad.status_code == 422
    again = await a.put("/api/admin/config", json={"photos": {"api_key": ""}})                    # empty keeps the saved key
    assert again.status_code == 200 and (await a.get("/api/admin/config")).json()["config"]["photos"]["api_key_set"] is True


def test_drawn_pictures_and_outside_photos_show_in_a_real_browser(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    from llm_agent import app_model
    from tests.test_chrome import RENDER
    m, _ = app_model.apply(app_model.new("Cafe", "food"), [
        {"op": "set_app", "platforms": ["android"]},
        {"op": "add_collection", "name": "menu", "fields": [{"key": "name", "type": "text"}, {"key": "price", "type": "price"}, {"key": "photo", "type": "image"}],
         "items": [{"name": "Flat white", "price": 180, "photo": "art:☕:flat white"}, {"name": "Cake", "price": 220, "photo": ""}]},
        {"op": "add_section", "page": "home", "template": "hero", "title": "Welcome", "src": "art:🍰:cafe"},
        {"op": "add_section", "page": "home", "template": "grid", "collection": "menu", "cols": 2}])
    design = designs.clean(json.loads(__import__("llm_agent.app_model", fromlist=["x"]).derive(m)["ui.android.json"]))
    (tmp_path / "render.js").write_text(RENDER.read_text())
    items = [{"id": "a", "name": "Flat white", "price": 180, "photo": "art:☕:flat white"}, {"id": "b", "name": "Cake", "price": 220, "photo": ""}]
    (tmp_path / "t.html").write_text('<meta name="viewport" content="width=device-width"><div id="r" style="height:700px;width:390px"></div><script src="render.js"></script>'
                                     f'<script>WB.render(document.getElementById("r"),{json.dumps(design)},"home",{{platform:"android",go:()=>{{}},data:{{menu:{json.dumps(items)}}}}});</script>')
    with sync.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception:
            pytest.skip("no browser available")
        pg = b.new_page(viewport={"width": 390, "height": 760})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"file://{tmp_path}/t.html")
        pg.wait_for_selector(".wb-el img")
        srcs = pg.eval_on_selector_all(".wb-el img", "els => els.map(e => e.src)")
        assert srcs and all(s.startswith("data:image/svg+xml") for s in srcs), srcs                     # the hero is drawn, not a broken box
        pg.wait_for_function("[...document.querySelectorAll('.wb-el img')].every(e => e.complete)", timeout=5000)      # decoding a picture takes a moment
        assert pg.eval_on_selector_all(".wb-el img", "els => els.every(e => e.complete && e.naturalWidth > 0)")
        assert not errs, errs
        b.close()


# ---- from the 2026-12-23 system report ----------------------------------------------------------------------------------

def test_the_reviewer_answer_is_read_through_reasoning_text_fences_and_plain_words():
    from llm_agent import reviewer
    body = '{"score": 7, "summary": "ok", "fixes": [{"where": "home", "problem": "p", "fix": "f", "severity": "high"}]}'
    for text in (body, "<think>let me think {not json}</think>\n" + body, "Here you go:\n```json\n" + body + "\n```\nHope it helps", "{x}\nSome {noise} then " + body):
        r = reviewer.parse(text)
        assert r["score"] == 7 and r["verdict"] == "fix" and r["fixes"][0]["severity"] == "high", text
    assert reviewer.parse("The app is decent. Score: 8/10, with a few spacing issues.")["score"] == 8
    assert reviewer.parse("no score here") == {} and reviewer.parse("") == {}


async def test_deleting_something_already_gone_is_not_a_failure(env):
    from llm_agent.tools import registry
    from llm_agent.tools.file_manager import WorkspaceFiles
    import tempfile
    d = tempfile.mkdtemp()
    f = WorkspaceFiles(d)
    f.write("a/x.txt", "hi")

    class RC:
        written_files = set()

    class Ctx:
        files, rc = f, RC()
        async def emit(self, *a, **k):
            pass
    assert (await registry._delete_file(Ctx(), {"path": "a/x.txt"}))["status"] == "success"
    again = await registry._delete_file(Ctx(), {"path": "a/x.txt"})
    assert again["status"] == "success" and "not there" in again["note"]


def test_edits_in_other_shapes_are_accepted_and_the_error_names_what_was_sent():
    from llm_agent.tools.file_manager import WorkspaceFiles, WorkspaceError
    import tempfile
    f = WorkspaceFiles(tempfile.mkdtemp())
    f.write("a.txt", "one two three")
    f.patch("a.txt", [{"old_str": "one", "new_str": "1"}, {"before": "two", "after": "2"}, {"find": "three", "replace": None}])
    assert f.read("a.txt")["content"].strip() == "1 2"
    try:
        f.patch("a.txt", [{"foo": "1", "bar": "2"}])
    except WorkspaceError as e:
        assert "You sent the fields: bar, foo" in str(e)


async def test_a_slow_browser_gets_a_deadline_and_a_note_not_a_bare_timeout(monkeypatch):
    from llm_agent import app_look
    import asyncio
    import time
    stuck = {"cancelled": False}

    async def never_finishes(files, live, findings):           # a browser that hangs, and is slow to shut down even when told to stop
        findings.append("a finding made before the deadline")
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            stuck["cancelled"] = True
            raise
    monkeypatch.setattr(app_look, "_look_html", never_finishes)
    monkeypatch.setattr(app_look, "DEADLINE", 0.05)
    t = time.monotonic()
    res = await app_look.look_html({"index.html": b"<html><body>hi</body></html>"})
    assert time.monotonic() - t < 2                              # answered at the deadline, not after the browser gave up
    assert "too slow" in res["note"] and "Do not retry" in res["note"] and res["findings"] == ["a finding made before the deadline"] and res["available"] is True
    await asyncio.sleep(0.05)
    assert stuck["cancelled"]                                    # and the browser task was told to stop


def test_browser_tools_get_more_time_than_a_file_read():
    from llm_agent.tools import registry
    specs = registry.build_registry()
    assert all(specs[n].min_timeout >= 150 for n in ("app_look", "app_see", "app_review")) and specs["read_file"].min_timeout == 0


# ---- found by playing the model through a real build (tuition booking app) ----------------------------------

def test_brief_understands_the_names_a_model_gives_its_fields():
    from llm_agent import app_brief
    b = app_brief.clean({"goal": "Students book tutors", "name": "TuitionHub", "must_have": "sign up; browse tutors, book a slot", "platform": "Android", "confirmed": "yes"})
    assert b["what"] == "Students book tutors" and b["brand"] == "TuitionHub" and b["confirmed"] is True
    assert b["features"] == ["sign up", "browse tutors", "book a slot"] and b["platforms"] == ["android"]
    assert app_brief.clean({"confirmed": "false"})["confirmed"] is False


def test_review_of_a_hand_written_app_does_not_invent_kit_problems():
    from llm_agent import app_brief
    b = app_brief.clean({"what": "x", "platforms": ["android"], "features": ["book a slot", "pay by card"], "confirmed": True})
    files = {"app.py": b"@app.post('/api/book')\ndef book(): ...", "static/index.html": b"<button>Book</button>"}
    res = app_brief.review_handwritten(b, files)
    assert "no Android pages" not in " ".join(res["problems"])
    verdicts = {f["feature"]: f["verdict"] for f in res["features"]}
    assert verdicts["book a slot"] == "mentioned in the code" and verdicts["pay by card"] == "not seen in the code"
    assert len(res["problems"]) == 1 and "pay by card" in res["problems"][0]


def test_data_check_does_not_ask_for_fake_accounts_or_their_bookings():
    import sqlite3, tempfile, os
    from llm_agent import data_check
    d = tempfile.mkdtemp()
    con = sqlite3.connect(os.path.join(d, "a.db"))
    con.executescript("""CREATE TABLE students(id INTEGER PRIMARY KEY, email TEXT, password_hash TEXT);
        CREATE TABLE tutors(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE slots(id INTEGER PRIMARY KEY, tutor_id INTEGER REFERENCES tutors(id));
        CREATE TABLE enrolments(id INTEGER PRIMARY KEY, who INTEGER REFERENCES students(id), label TEXT);
        CREATE TABLE catalog(id INTEGER PRIMARY KEY, title TEXT);
        CREATE TABLE members_area(id INTEGER PRIMARY KEY, note TEXT);
        INSERT INTO tutors(name) VALUES('Tutor One sample');""")
    con.commit(); con.close()
    from pathlib import Path
    got = data_check.table_samples(Path(d))
    assert "students" not in got and "enrolments" not in got and "members_area" not in got       # people's own data: empty is normal
    assert "tutors" in got and "catalog" in got and "slots" in got                                 # content: judged (catalog is not a log)


def test_data_check_tries_routes_that_take_an_id():
    from llm_agent import data_check
    files = {"app.py": b"@app.get('/api/tutors/<int:tid>')\ndef t(tid): ...\n@app.route('/api/slots/<slot>')\ndef s(slot): ..."}
    r = data_check.routes(files, [])
    assert "/api/tutors/1" in r and "/api/slots/1" in r


def test_an_empty_state_written_as_no_x_yet_counts():
    from llm_agent import uilint
    out = uilint.lint({"index.html": "<nav></nav><p>No bookings yet.</p><style>:root{--a:1}</style>"})
    assert not any("No empty state" in x for x in out)


def test_a_table_with_sign_in_credentials_gets_the_users_page_whatever_it_is_called(tmp_path):
    import sqlite3
    from llm_agent import autoadmin
    con = sqlite3.connect(tmp_path / "a.db")
    con.executescript("""CREATE TABLE students(id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT, password_hash TEXT NOT NULL, plan TEXT DEFAULT 'free', blocked INTEGER DEFAULT 0);
        CREATE TABLE tutors(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT);
        INSERT INTO students(email,name,password_hash) VALUES('a@x.com','A','pbkdf2:xyz');""")
    con.commit(); con.close()
    sc = autoadmin.schema(str(tmp_path))
    by = {c["name"]: c for c in sc["collections"]}
    assert by["students"]["kind"] == "users" and by["students"]["label"] == "Users"
    assert by["tutors"].get("kind") != "users"                                    # an email column alone is not a login
    assert "password_hash" not in [f["key"] for f in by["students"]["fields"]]
