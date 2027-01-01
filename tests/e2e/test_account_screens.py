"""Real-browser checks for sign-in help (forgot / reset / Google), the profile photo, the plan tag and crown, Docs arrows and Memory notes."""
import hashlib
import io
import sqlite3
import time

import httpx

from tests.e2e.conftest import ADMIN_PASSWORD, open_workbench, register, sign_in


def _png(path, color=(200, 60, 90)):
    from PIL import Image
    im = Image.new("RGB", (640, 400), color)
    im.save(path, "PNG")
    return str(path)


def test_docs_pages_have_previous_and_next_arrows(server, make_page):
    pg = make_page()
    pg.goto(server)
    pg.wait_for_selector(".home-hero")
    pg.click(".home-drop:has-text('Docs') .home-link")
    pg.wait_for_selector(".home-menu:not([hidden])")
    hrefs = [a.get_attribute("href") for a in pg.locator(".home-menu:not([hidden]) a").all()]
    assert len(hrefs) >= 3
    pg.goto(server + "/" + hrefs[0])
    pg.wait_for_selector(".page-steps")
    assert pg.locator(".page-step.prev").count() == 0 and pg.locator(".page-step.next").count() == 1
    seen = [pg.inner_text(".home-page h1")]
    for _ in hrefs[1:]:
        pg.click(".page-step.next")
        pg.wait_for_function("(t) => document.querySelector('.home-page h1').textContent !== t", arg=seen[-1])
        seen.append(pg.inner_text(".home-page h1"))
    assert len(set(seen)) == len(hrefs)                       # every docs page was reached by arrows only
    assert pg.locator(".page-step.next").count() == 0 and pg.locator(".page-step.prev").count() == 1
    pg.click(".page-step.prev")
    pg.wait_for_function("(t) => document.querySelector('.home-page h1').textContent !== t", arg=seen[-1])
    assert pg.inner_text(".home-page h1") == seen[-2]
    pg.goto(server + "/#/page/about")                          # a page outside the Docs group has no arrows
    pg.wait_for_selector(".home-page h1")
    assert pg.locator(".page-steps").count() == 0
    assert not pg.stray() and not pg.errors


def test_docs_arrows_fit_a_phone(server, make_page):
    pg = make_page(390, 800)
    pg.goto(server + "/#/home")
    pg.wait_for_selector(".home-hero")
    pg.click(".home-burger")
    pg.click(".home-drop:has-text('Docs') .home-link")
    pg.click(".home-menu:not([hidden]) a >> nth=1")
    pg.wait_for_selector(".page-steps")
    assert pg.locator(".page-step").count() >= 2 and not pg.hscroll()


def test_forgot_password_screen_is_honest_when_mail_is_not_set_up(server, make_page):
    pg = make_page()
    pg.goto(server + "/#/login")
    pg.wait_for_selector(".auth")
    if "Create account" in pg.inner_text(".auth-form button[type=submit]"):
        pg.click(".switch button")
    assert pg.locator(".forgot-link").count() == 1
    assert pg.locator(".google-btn").count() == 0              # not configured: no Google button
    pg.click(".forgot-link")
    assert "Forgot your password?" in pg.inner_text(".auth-form")
    pg.fill("#af", "nobody-at-all")
    pg.click(".auth-form button[type=submit]")
    pg.wait_for_selector("text=Ask your administrator")
    assert "not set up" in pg.inner_text(".auth-form")
    pg.click("text=Back to sign in")
    pg.wait_for_selector("#ap")
    assert not pg.stray() and not pg.errors


def test_a_reset_link_chooses_a_new_password_once(server, data_dir, make_page):
    pg = make_page()
    register(pg, server, "forgetful", "old-password-1")
    pg.goto(server + "/#/home")
    pg.evaluate("fetch('/api/auth/logout', {method: 'POST'})")
    token = "t" * 43
    con = sqlite3.connect(f"{data_dir}/app.db")
    con.execute("INSERT INTO password_resets (token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
                (hashlib.sha256(token.encode()).hexdigest(), "forgetful", time.time(), time.time() + 1800))
    con.commit(); con.close()
    pg = make_page()
    pg.goto(server + "/#/reset/" + token)
    pg.wait_for_selector("text=Choose a new password")
    assert "forgetful" in pg.inner_text(".auth-form")
    assert token not in pg.url                                 # the token left the address bar
    pg.fill("#rp1", "new-password-22")
    pg.fill("#rp2", "different-pass-33")
    pg.click(".auth-form button[type=submit]")
    pg.wait_for_selector("text=not the same")
    pg.fill("#rp2", "new-password-22")
    pg.click(".auth-form button[type=submit]")
    pg.wait_for_selector("text=Password changed")
    c = httpx.Client(base_url=server)
    assert c.post("/api/auth/login", json={"username": "forgetful", "password": "old-password-1"}).status_code in (400, 401)
    assert c.post("/api/auth/login", json={"username": "forgetful", "password": "new-password-22"}).status_code == 200
    pg2 = make_page()                                          # the link is single use
    pg2.goto(server + "/#/reset/" + token)
    pg2.wait_for_selector("text=This link cannot be used")
    pg2.click("text=Get a new link")
    pg2.wait_for_selector("text=Forgot your password?")
    assert not pg.stray() and not pg.errors


def test_a_wrong_reset_link_says_so(server, make_page):
    pg = make_page()
    pg.goto(server + "/#/reset/" + "z" * 43)
    pg.wait_for_selector("text=This link cannot be used")
    pg.goto(server + "/#/reset")
    pg.wait_for_selector("text=This link cannot be used")
    assert [e for e in pg.errors if "400" not in e] == []      # the refused token shows as a 400 in the console, which is the point


def test_the_google_button_appears_only_when_google_is_set_up(server, admin_api, make_page):
    try:
        assert admin_api.put("/api/admin/config", json={"google": {"client_id": "123-abc.apps.googleusercontent.com", "api_key": "secret-xyz"}}).status_code == 200
        pg = make_page()
        pg.goto(server + "/#/login")
        pg.wait_for_selector(".google-btn")
        assert pg.get_attribute(".google-btn", "href") == "/api/auth/google/start"
        r = httpx.get(server + "/api/auth/google/start", follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"].startswith("https://accounts.google.com/") and "code_challenge=" in r.headers["location"]
        assert "secret-xyz" not in admin_api.get("/api/admin/config").text
        pg.goto(server + "/#/login?error=This%20Google%20account%20is%20not%20allowed")      # what the callback sends back on a refusal
        pg.wait_for_selector(".form-error:not([hidden])")
        assert "not allowed" in pg.inner_text(".form-error")
        assert "error=" not in pg.url
    finally:
        admin_api.put("/api/admin/config", json={"google": {"client_id": ""}})
    pg = make_page()
    pg.goto(server + "/#/login")
    pg.wait_for_selector(".auth")
    assert pg.locator(".google-btn").count() == 0


def test_admin_sign_in_tab_shows_the_redirect_address(server, make_page):
    pg = make_page()
    sign_in(pg, server, "admin", ADMIN_PASSWORD)
    pg.goto(server + "/#/admin")
    pg.wait_for_selector(".tabs, [role=tablist]")
    pg.click("text=Sign-in")
    pg.wait_for_selector("text=Redirect address to give Google")
    assert server + "/api/auth/google/callback" in pg.inner_text(".fields")
    assert "Forgot password" in pg.inner_text("body") and not pg.stray() and not pg.errors


def test_plan_tag_crown_and_photo_follow_the_account(server, admin_api, make_page, tmp_path):
    pg = make_page()
    register(pg, server, "crowny", "crown-pass-123")
    open_workbench(pg, server)
    assert pg.inner_text(".account .plan-pill").strip() == "Member" or pg.inner_text(".account .plan-pill").strip() == "Free"
    assert pg.locator(".account .avatar .crown").count() == 0
    assert admin_api.post("/api/admin/users/crowny/plan", json={"plan": "pro"}).status_code == 200
    pg.evaluate("document.dispatchEvent(new Event('visibilitychange'))")      # the tab is shown again: the tag is re-read
    pg.wait_for_function("() => document.querySelector('.account .plan-pill').textContent.trim() === 'Pro'")
    assert pg.locator(".account .avatar .crown").count() == 0                  # Pro has no crown
    assert admin_api.post("/api/admin/users/crowny/plan", json={"plan": "master"}).status_code == 200
    pg.reload(); pg.wait_for_selector(".shell")
    pg.wait_for_function("() => document.querySelector('.account .plan-pill').textContent.trim() === 'Master'")
    assert pg.locator(".account .avatar .crown").count() == 1

    pg.goto(server + "/#/profile")
    pg.wait_for_selector(".photo-box")
    assert pg.locator(".photo-box .avatar-img").count() == 0
    pg.set_input_files(".photo-box input[type=file]", _png(tmp_path / "me.png"))
    pg.wait_for_selector(".photo-box .avatar-img", state="attached")
    pg.wait_for_selector(".account .avatar .avatar-img", state="attached")
    pg.wait_for_function("() => document.querySelector('.photo-box .avatar-img').naturalWidth > 0")
    assert pg.locator(".photo-box .avatar .crown").count() == 1                # the crown sits on the picture
    got = pg.evaluate("fetch('/api/account/photo').then(async r => [r.status, r.headers.get('content-type'), (await r.blob()).size])")
    assert got[0] == 200 and got[1] == "image/webp" and got[2] > 100
    assert httpx.get(server + "/api/account/photo").status_code in (401, 403)  # private to the owner
    pg.click("text=Remove")
    pg.wait_for_function("() => document.querySelectorAll('.photo-box .avatar-img').length === 0")
    assert pg.locator(".account .avatar .avatar-img").count() == 0
    assert not pg.stray() and not pg.errors


def test_a_file_that_is_not_a_picture_is_refused_with_a_message(server, make_page, tmp_path):
    pg = make_page()
    register(pg, server, "notapic", "notapic-pass-1")
    pg.goto(server + "/#/profile")
    pg.wait_for_selector(".photo-box")
    bad = tmp_path / "x.png"
    bad.write_bytes(b"this is not an image at all")
    pg.set_input_files(".photo-box input[type=file]", str(bad))
    pg.wait_for_selector(".toast")
    assert pg.locator(".photo-box .avatar-img").count() == 0


def test_the_crown_is_not_clipped_on_a_phone(server, admin_api, make_page):
    pg = make_page()
    register(pg, server, "phonecrown", "phone-pass-123")
    assert admin_api.post("/api/admin/users/phonecrown/plan", json={"plan": "master"}).status_code == 200
    pg = make_page(390, 800)
    sign_in(pg, server, "phonecrown", "phone-pass-123")
    pg.goto(server + "/#/home")
    pg.wait_for_selector(".home-avatar .crown")
    box = pg.locator(".home-avatar .crown").bounding_box()
    assert box and box["y"] >= 0 and box["x"] >= 0 and not pg.hscroll()
    pg.click(".home-avatar")
    assert pg.inner_text(".home-menu.account .plan-pill").strip() == "Master"


def test_memory_notes_can_be_written_edited_and_deleted(server, make_page):
    pg = make_page()
    register(pg, server, "notetaker", "notes-pass-123")
    pg.goto(server + "/#/memory")
    pg.wait_for_selector("text=New note")
    pg.click("text=New note")
    pg.fill("input[aria-label='Note title']", "Salon plan")
    pg.fill("textarea[aria-label='Note text']", "Booking app with a calendar.")
    pg.click("text=Save note")
    pg.wait_for_selector("summary:has-text('Salon plan')")
    pg.click("summary:has-text('Salon plan')")
    pg.click("button:has-text('Edit')")
    pg.fill("textarea[aria-label='Note text']", "Booking app with a calendar and reminders.")
    pg.click("text=Save changes")
    pg.wait_for_selector("text=Note saved")
    pg.click("summary:has-text('Salon plan')")
    assert "reminders" in pg.inner_text(".list-row")
    pg.click("text=New note")                                   # the same title again: refused with a reason, nothing is lost
    pg.fill("input[aria-label='Note title']", "Salon plan")
    pg.fill("textarea[aria-label='Note text']", "A second note with the same title.")
    pg.click("text=Save note")
    pg.click("summary:has-text('Salon plan')")
    pg.click("button:has-text('Delete')")                       # asks first
    pg.wait_for_selector("dialog[open]")
    pg.click("dialog[open] button:has-text('Cancel')")
    assert pg.locator("summary:has-text('Salon plan')").count() >= 1
    pg.click("button:has-text('Delete')")
    pg.click("dialog[open] button:has-text('Delete note')")
    pg.wait_for_selector("text=No notes yet")
    assert not pg.stray() and not pg.errors


def test_writing_a_chat_up_shows_progress_and_the_result(server, make_page):
    pg = make_page()
    register(pg, server, "writer", "writer-pass-123")
    open_workbench(pg, server)
    pg.fill("textarea[aria-label=Message]", "Let's plan a salon booking app with a calendar")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".turn-ai", timeout=15000)
    pg.goto(server + "/#/memory")
    pg.wait_for_selector("text=Write it up as notes")
    pg.click("text=Write it up as notes")
    pg.wait_for_selector("summary:has-text('Salon app plan')", timeout=15000)
    pg.click("text=Write it up as notes")                          # again: the same note is updated, not copied
    pg.wait_for_selector("text=updated")
    assert pg.locator("summary:has-text('Salon app plan')").count() == 1
    assert not pg.stray() and not pg.errors
