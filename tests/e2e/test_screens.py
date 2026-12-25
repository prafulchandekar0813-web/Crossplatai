"""Real Chromium against a real server: the screens people use every day must open, show no stray text and fit a phone."""

from tests.e2e.conftest import ADMIN_PASSWORD, fill_sign_up, open_workbench, register, sign_in


def test_home_page_menu_docs_and_footer(server, make_page):
    pg = make_page()
    pg.goto(server)
    pg.wait_for_selector(".home-hero")
    assert "Crossplatai" in pg.inner_text(".home-brand-text")
    assert pg.inner_text(".home-login").strip() == "Log in"
    nav = pg.inner_text(".home-nav")
    for item in ("Home", "Product", "Docs", "About"):
        assert item in nav
    assert nav.index("Product") < nav.index("Docs") < nav.index("About")
    pg.click(".home-drop:has-text('Docs') .home-link")
    pg.wait_for_selector(".home-menu:not([hidden])")
    assert len(pg.locator(".home-menu:not([hidden]) a").all()) == 5
    pg.click(".home-menu:not([hidden]) a >> nth=0")
    pg.wait_for_selector(".home-page")
    assert pg.inner_text(".home-page h1").strip()
    assert "Crossplatai" in pg.inner_text(".home-foot")
    assert not pg.stray() and not pg.errors


def test_home_page_fits_a_phone(server, make_page):
    pg = make_page(390, 800)
    pg.goto(server)
    pg.wait_for_selector(".home-hero")
    assert not pg.hscroll()
    assert pg.is_visible(".home-cta .btn")
    assert not pg.errors


def test_build_button_asks_for_sign_up_then_opens_the_workbench_and_logout_returns_home(server, make_page):
    pg = make_page()
    pg.goto(server)
    pg.wait_for_selector(".home-hero")
    pg.click(".home-cta .btn")
    fill_sign_up(pg, "e2e_alice", "password-123")                   # signing up from Build lands in the workbench, not back Home
    pg.wait_for_selector(".shell")
    assert "workbench" in pg.evaluate("location.hash") or pg.is_visible(".shell")
    pg.click(".rail .brand a")                                      # the name in the sidebar leads back Home
    pg.wait_for_selector(".home-hero")
    assert pg.locator(".home-avatar").count() == 1 and pg.locator(".home-login").count() == 0
    pg.click(".home-avatar")
    pg.wait_for_selector(".home-menu.account:not([hidden])")
    assert "Admin" not in pg.inner_text(".home-menu.account").replace("Administrator", "")      # an ordinary user never sees the Admin entry
    pg.click(".home-menu.account >> text=Log out")
    pg.wait_for_selector(".home-login")
    assert not pg.errors


def test_a_chat_message_gets_an_answer(server, make_page):
    pg = make_page()
    register(pg, server, "e2e_chatter", "password-123")
    open_workbench(pg, server)
    pg.fill("textarea[aria-label=Message]", "hello from the browser test")
    pg.keyboard.press("Enter")
    pg.wait_for_selector(".turn-user")
    assert "hello from the browser test" in pg.inner_text(".turn-user")
    pg.wait_for_selector(".turn-ai:has-text('Echo: hello from the browser test')", timeout=15000)
    assert not pg.stray() and not pg.errors


def test_the_workbench_fits_a_phone(server, make_page):
    pg = make_page(390, 800)
    register(pg, server, "e2e_phone", "password-123")
    open_workbench(pg, server)
    assert not pg.hscroll()


def test_admin_tabs_open_without_errors(server, make_page):
    pg = make_page()
    sign_in(pg, server, "admin", ADMIN_PASSWORD)
    pg.goto(server + "/#/admin")
    pg.wait_for_selector(".tabs .tab")
    names = [t.strip() for t in pg.locator(".tabs .tab").all_inner_texts()]
    assert "Designer" not in names
    for want in ("Limits", "Security", "Quality", "Model", "Home page"):
        assert any(want in n for n in names), (want, names)
    for i in range(len(names)):
        pg.locator(".tabs .tab").nth(i).click()
        pg.wait_for_timeout(350)
        assert not pg.stray(), (names[i], pg.stray())
    pg.locator(".tabs .tab", has_text="Limits").first.click()
    body = pg.inner_text("body").lower()
    assert "developer" in body and "same time" in body
    assert not pg.errors, pg.errors


def test_an_ordinary_user_cannot_open_admin(server, make_page):
    pg = make_page()
    register(pg, server, "e2e_curious", "password-123")
    open_workbench(pg, server)
    pg.goto(server + "/#/admin")
    pg.wait_for_timeout(800)
    assert pg.locator(".tabs .tab", has_text="Security").count() == 0
    r = pg.request.get(server + "/api/admin/security")
    assert r.status in (401, 403)
