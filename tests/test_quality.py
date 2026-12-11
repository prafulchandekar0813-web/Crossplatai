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
        assert pg.eval_on_selector_all(".wb-el img", "els => els.every(e => e.complete && e.naturalWidth > 0)")
        assert not errs, errs
        b.close()
