"""Plan tags, profile photo, forgot password by e-mail link, and sign in with Google."""
import asyncio
import base64
import io
import re

import httpx
import pytest
from PIL import Image

from llm_agent.google_login import GoogleError, GoogleLogin
from llm_agent.mail import Mailer


def png(w=600, h=300, color=(200, 30, 90)):
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


async def me(c):
    return (await c.get("/api/bootstrap")).json()["user"]


# ---- the Free / Pro / Master tag ----------------------------------------------------------------------------------------------------------------------
async def test_the_tag_follows_the_subscription(env):
    c = await env.signup("tagger", plan="free")
    assert (await me(c))["plan"] == "free"
    await env.orch.plans.grant("tagger", "pro", "monthly")
    assert (await me(c))["plan"] == "pro"
    await env.orch.plans.grant("tagger", "master", "yearly")
    assert (await me(c))["plan"] == "master"
    await env.orch.db.execute("UPDATE subscriptions SET expires_at=? WHERE user_id=?", (1.0, "tagger"))       # an expired subscription is Free again
    assert (await me(c))["plan"] == "free"
    admin = await env.new_client()
    assert (await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})).json()["user"]["plan"] == "master"


# ---- profile photo ------------------------------------------------------------------------------------------------------------------------------------
async def test_a_profile_photo_is_cropped_stored_and_private(env):
    c = await env.signup("pic", plan="free")
    other = await env.signup("other", plan="free")
    assert (await me(c))["photo"] == 0 and (await c.get("/api/account/photo")).status_code == 404
    r = await c.post("/api/account/photo", json={"image": "data:image/png;base64," + png()})
    assert r.status_code == 200 and (await me(c))["photo"] == r.json()["photo"] > 0
    got = await c.get("/api/account/photo")
    assert got.status_code == 200 and got.headers["content-type"] == "image/webp" and got.headers["x-content-type-options"] == "nosniff"
    assert Image.open(io.BytesIO(got.content)).size == (256, 256)                     # a wide picture became a square
    assert (await other.get("/api/account/photo")).status_code == 404 and (await me(other))["photo"] == 0       # each person sees only their own
    assert (await (await env.new_client()).get("/api/account/photo")).status_code == 401
    assert (await c.delete("/api/account/photo")).status_code == 200 and (await me(c))["photo"] == 0


async def test_things_that_are_not_pictures_are_refused(env):
    c = await env.signup("bad", plan="free")
    for payload in (base64.b64encode(b"<svg onload=alert(1)></svg>").decode(), base64.b64encode(b"MZ\x90\x00 not a picture").decode(), "!!!not base64", ""):
        assert (await c.post("/api/account/photo", json={"image": payload})).status_code == 400
    big = io.BytesIO()
    Image.new("RGB", (5600, 5600), (1, 2, 3)).save(big, "PNG")                         # 31 megapixels
    assert (await c.post("/api/account/photo", json={"image": base64.b64encode(big.getvalue()).decode()})).status_code == 400
    assert (await me(c))["photo"] == 0


# ---- forgot password ----------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def mails(env, monkeypatch):
    sent = []

    async def send(self, to, subject, text, html=""):
        sent.append({"to": to, "subject": subject, "text": text, "html": html})
    monkeypatch.setattr(Mailer, "enabled", property(lambda s: True))
    monkeypatch.setattr(Mailer, "send", send)
    env.settings.update({"public_url": "https://crossplat.example"})
    return sent


async def verified(env, name, email="dana@example.com"):
    c = await env.signup(name, plan="free")
    await env.orch.db.execute("UPDATE users SET email=?, email_verified=1 WHERE user_id=?", (email, name))
    return c


async def settle():
    await asyncio.sleep(0.05)                                       # the mail is sent in the background


def token_in(mail):
    return re.search(r"/#/reset/([\w\-]+)", mail["text"]).group(1)


async def test_a_reset_link_is_e_mailed_once_and_changes_the_password(env, mails):
    old = await verified(env, "dana")
    anon = await env.new_client()
    r = await anon.post("/api/auth/forgot", json={"identifier": "Dana"})
    assert r.status_code == 200 and r.json()["email_ready"] is True
    await settle()
    assert len(mails) == 1 and mails[0]["to"] == "dana@example.com"
    assert "https://crossplat.example/#/reset/" in mails[0]["text"] and "https://crossplat.example/#/reset/" in mails[0]["html"]
    tok = token_in(mails[0])
    assert (await anon.post("/api/auth/reset/check", json={"token": tok})).json() == {"user": "dana"}
    short = await anon.post("/api/auth/reset", json={"token": tok, "password": "short"})
    assert short.status_code == 400 and (await anon.post("/api/auth/reset/check", json={"token": tok})).status_code == 200      # a typo does not burn the link
    assert (await anon.post("/api/auth/reset", json={"token": tok, "password": "a-new-password-9"})).json()["ok"] is True
    assert (await anon.post("/api/auth/reset", json={"token": tok, "password": "another-pass-9"})).status_code == 400            # single use
    assert (await anon.post("/api/auth/login", json={"username": "dana", "password": "a-new-password-9"})).status_code == 200
    assert (await anon.post("/api/auth/login", json={"username": "dana", "password": "password-123"})).status_code == 401
    assert (await old.get("/api/account")).status_code == 401                     # the device that was signed in is signed out


async def test_the_answer_never_tells_whether_an_account_exists(env, mails):
    await verified(env, "real")
    await env.signup("noemail", plan="free")
    await env.orch.db.execute("UPDATE users SET email='x@example.com', email_verified=0 WHERE user_id='noemail'")      # typed in, never verified
    anon = await env.new_client()
    answers = []
    for who in ("real", "ghost", "noemail", "x@example.com", "admin"):
        r = await anon.post("/api/auth/forgot", json={"identifier": who})
        answers.append((r.status_code, r.json()))
    assert len(set(map(str, answers))) == 1
    await settle()
    assert [m["to"] for m in mails] == ["dana@example.com"]                           # only the verified address of a real account got a mail


async def test_the_link_comes_from_our_address_not_from_the_request(env, mails):
    await verified(env, "victim")
    anon = await env.new_client()
    await anon.post("/api/auth/forgot", json={"identifier": "victim"}, headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    await settle()
    assert "evil.example" not in mails[0]["text"] + mails[0]["html"] and "https://crossplat.example/#/reset/" in mails[0]["text"]


async def test_a_new_link_cancels_the_old_one_and_asking_is_limited(env, mails):
    await verified(env, "limit")
    anon = await env.new_client()
    for _ in range(3):
        await anon.post("/api/auth/forgot", json={"identifier": "limit"})
    await settle()
    first, last = token_in(mails[0]), token_in(mails[2])
    assert (await anon.post("/api/auth/reset/check", json={"token": first})).status_code == 400
    assert (await anon.post("/api/auth/reset/check", json={"token": last})).status_code == 200
    await anon.post("/api/auth/forgot", json={"identifier": "limit"})
    await settle()
    assert len(mails) == 3                                                           # three a day per account
    hits = [(await anon.post("/api/auth/forgot", json={"identifier": f"nobody{i}"})).status_code for i in range(12)]
    assert 429 in hits                                                               # and a limit per address


async def test_an_expired_link_and_a_guessed_link_do_nothing(env, mails):
    await verified(env, "late")
    anon = await env.new_client()
    await anon.post("/api/auth/forgot", json={"identifier": "late"})
    await settle()
    tok = token_in(mails[0])
    await env.orch.db.execute("UPDATE password_resets SET expires_at=1")
    assert (await anon.post("/api/auth/reset", json={"token": tok, "password": "a-new-password-9"})).status_code == 400
    assert (await anon.post("/api/auth/reset", json={"token": "guess", "password": "a-new-password-9"})).status_code == 400
    assert (await anon.post("/api/auth/login", json={"username": "late", "password": "password-123"})).status_code == 200


async def test_without_mail_set_up_nothing_is_sent_and_the_screen_can_say_so(env, monkeypatch):
    monkeypatch.setattr(Mailer, "enabled", property(lambda s: False))
    await verified(env, "nomail")
    anon = await env.new_client()
    r = await anon.post("/api/auth/forgot", json={"identifier": "nomail"})
    assert r.json() == {"ok": True, "email_ready": False}
    assert (await anon.get("/api/bootstrap")).json()["auth"]["reset"] is False


# ---- sign in with Google ------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def google(env, monkeypatch):
    env.settings.update({"public_url": "https://crossplat.example", "google": {"client_id": "cid.apps.googleusercontent.com", "api_key": "secret"}})
    box = {"who": {"sub": "g-1", "email": "asha@gmail.com", "name": "Asha Rao"}}

    async def identity(self, code, verifier, redirect_uri):
        if code == "bad":
            raise GoogleError("Google did not accept the sign-in. Try again.")
        return box["who"]
    monkeypatch.setattr(GoogleLogin, "identity", identity)
    return box


async def go_google(anon, code="good", state=None):
    start = await anon.get("/api/auth/google/start")
    assert start.status_code == 302
    sent = re.search(r"state=([\w\-]+)", start.headers["location"]).group(1)
    return start, await anon.get("/api/auth/google/callback", params={"code": code, "state": state or sent})


async def test_the_google_button_only_shows_when_it_is_set_up(env):
    anon = await env.new_client()
    assert (await anon.get("/api/bootstrap")).json()["auth"]["google"] is False
    assert "/#/login?error=" in (await anon.get("/api/auth/google/start")).headers["location"]
    env.settings.update({"google": {"client_id": "cid", "api_key": "secret"}})
    assert (await anon.get("/api/bootstrap")).json()["auth"]["google"] is True
    admin = await env.new_client()
    await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
    shown = (await admin.get("/api/admin/config")).json()
    shown = shown.get("config", shown)["google"]
    assert "api_key" not in shown and shown["api_key_set"] is True and shown["client_id"] == "cid"          # the secret is never sent to a browser


async def test_signing_up_with_google_creates_an_account_and_signing_in_again_finds_it(env, google):
    anon = await env.new_client()
    start, back = await go_google(anon)
    q = start.headers["location"]
    assert q.startswith("https://accounts.google.com/") and "client_id=cid.apps" in q and "code_challenge_method=S256" in q and "crossplat.example%2Fapi%2Fauth%2Fgoogle%2Fcallback" in q
    assert back.status_code == 302 and back.headers["location"] == "/#/chat"
    user = await me(anon)
    assert user["user_id"] == "asha" and user["plan"] == "free"
    row = await env.orch.db.fetchone("SELECT email, email_verified, google_sub, full_name FROM users WHERE user_id='asha'")
    assert (row["email"], row["email_verified"], row["google_sub"], row["full_name"]) == ("asha@gmail.com", 1, "g-1", "Asha Rao")
    again = await env.new_client()
    _, back2 = await go_google(again)
    assert (await me(again))["user_id"] == "asha"
    assert (await env.orch.db.fetchone("SELECT COUNT(*) AS n FROM users"))["n"] == 1
    google["who"] = {"sub": "g-2", "email": "asha@other.com", "name": "Another Asha"}              # a second person with the same first part of the address
    third = await env.new_client()
    await go_google(third)
    assert (await me(third))["user_id"] not in ("", "asha")


async def test_google_never_logs_into_an_account_only_because_the_typed_address_matches(env, google):
    victim = await env.signup("pretender", plan="free")
    await env.orch.db.execute("UPDATE users SET email='asha@gmail.com', email_verified=0 WHERE user_id='pretender'")     # typed in, never verified
    anon = await env.new_client()
    await go_google(anon)
    assert (await me(anon))["user_id"] != "pretender"
    mine = await env.signup("rightful", plan="free")
    await env.orch.db.execute("UPDATE users SET email='nina@gmail.com', email_verified=1 WHERE user_id='rightful'")      # verified with a one-time code
    google["who"] = {"sub": "g-9", "email": "nina@gmail.com", "name": "Nina"}
    again = await env.new_client()
    await go_google(again)
    assert (await me(again))["user_id"] == "rightful"                                 # a verified address links to its own account


async def test_google_checks_state_and_refuses_the_rest(env, google):
    anon = await env.new_client()
    _, back = await go_google(anon, state="forged")
    assert "/#/login?error=" in back.headers["location"] and (await me(anon)) is None
    _, bad = await go_google(await env.new_client(), code="bad")
    assert "/#/login?error=" in bad.headers["location"]
    nocookie = await env.new_client()
    assert "/#/login?error=" in (await nocookie.get("/api/auth/google/callback", params={"code": "good", "state": "x"})).headers["location"]
    await env.signup("susp", plan="free")
    await env.orch.db.execute("UPDATE users SET google_sub='g-1', disabled=1 WHERE user_id='susp'")
    s = await env.new_client()
    _, blocked = await go_google(s)
    assert "suspended" in blocked.headers["location"] and (await me(s)) is None
    env.settings.update({"allow_registration": False})
    google["who"] = {"sub": "g-77", "email": "new@gmail.com", "name": "New"}
    closed = await env.new_client()
    _, no = await go_google(closed)
    assert "closed" in no.headers["location"] and (await me(closed)) is None


async def test_google_must_confirm_the_address():
    def handler(request):
        if request.url.path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t"})
        return httpx.Response(200, json={"sub": "1", "email": "a@gmail.com", "email_verified": False})
    g = GoogleLogin(lambda: "cid", lambda: "sec", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(GoogleError, match="not verified"):
        await g.identity("c", "v", "https://x/cb")
    ok = GoogleLogin(lambda: "cid", lambda: "sec", httpx.AsyncClient(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"access_token": "t"}) if r.url.path.endswith("/token") else httpx.Response(200, json={"sub": "1", "email": "A@Gmail.com", "email_verified": True, "name": "A"}))))
    assert (await ok.identity("c", "v", "https://x/cb")) == {"sub": "1", "email": "a@gmail.com", "name": "A"}
