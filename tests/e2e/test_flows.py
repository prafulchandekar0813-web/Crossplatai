"""Real Chromium: the actions behind each screen, not only that the screen opens."""
from playwright.sync_api import expect

from tests.e2e.conftest import ADMIN_PASSWORD, open_workbench, register, sign_in


def send(pg, text):
    pg.fill("textarea[aria-label=Message]", text)
    pg.keyboard.press("Enter")
    pg.wait_for_selector(f".turn-ai:has-text('Echo: {text}')", timeout=15000)


def test_chats_are_listed_reopened_and_deleted(server, make_page):
    pg = make_page()
    register(pg, server, "flow_chats", "password-123")
    open_workbench(pg, server)
    send(pg, "first question")
    pg.click(".new-chat")
    pg.wait_for_selector(".empty")
    send(pg, "second question")
    expect(pg.locator(".session")).to_have_count(2)
    titles = pg.locator(".session .title").all_inner_texts()
    assert any("first" in t for t in titles) and any("second" in t for t in titles), titles
    pg.locator(".session", has_text="first question").click()
    pg.wait_for_selector(".turn-user:has-text('first question')")
    assert pg.locator(".turn-user:has-text('second question')").count() == 0          # each chat shows its own history
    pg.locator(".session", has_text="first question").hover()
    pg.locator(".session", has_text="first question").locator(".del").click()
    pg.click("dialog .btn.danger")
    expect(pg.locator(".session .title", has_text="first question")).to_have_count(0)
    pg.reload()
    pg.wait_for_selector(".shell")
    assert not any("first question" in t for t in pg.locator(".session .title").all_inner_texts())          # it stays deleted
    assert not pg.errors


def test_the_empty_chat_offers_app_building_starters_that_fill_the_box(server, make_page):
    pg = make_page()
    register(pg, server, "flow_starters", "password-123")
    open_workbench(pg, server)
    pg.wait_for_selector(".example")                              # the empty chat draws after the shell: wait for it, do not race it
    cards = pg.locator(".example")
    assert cards.count() == 3 and "Build an app" in cards.first.inner_text()
    cards.first.click()
    assert "café" in pg.input_value("textarea[aria-label=Message]")


def test_memory_can_be_added_and_removed(server, make_page):
    pg = make_page()
    register(pg, server, "flow_memory", "password-123")
    open_workbench(pg, server)
    pg.locator(".nav-item", has_text="Memory").click()
    pg.wait_for_selector("input[placeholder^='For example']")
    pg.fill("input[placeholder^='For example']", "I prefer short answers")
    pg.click("button:has-text('Add') >> nth=0")
    pg.wait_for_selector(".list-row:has-text('I prefer short answers')")
    assert "1 of 100 memories used" in pg.inner_text("body")
    pg.locator(".list-row:has-text('I prefer short answers') button").last.click()
    pg.wait_for_selector("text=Nothing remembered yet")


def test_profile_saves_rejects_bad_input_and_the_password_can_be_changed(server, make_page):
    pg = make_page()
    register(pg, server, "flow_profile", "password-123")
    open_workbench(pg, server)
    pg.goto(server + "/#/profile")
    pg.wait_for_selector("#pf-name")
    h = lambda sel: pg.evaluate(f"getComputedStyle(document.querySelector('{sel}')).height")
    assert h("#pf-name") == h("#pf-phone") == h("#pf-email")                         # the three boxes look alike
    pg.fill("#pf-name", "Flow Tester")
    pg.fill("#pf-phone", "98765 43210")
    pg.fill("#pf-email", "not-an-email")
    pg.click("button:has-text('Save profile')")
    pg.wait_for_selector("#toasts .toast.bad, #toasts [class*=bad]", timeout=5000)           # a bad e-mail is refused in words
    pg.fill("#pf-email", "flow@example.com")
    pg.click("button:has-text('Save profile')")
    pg.wait_for_selector("#toasts >> text=Profile saved")
    pg.reload()
    pg.goto(server + "/#/profile")
    pg.wait_for_selector("#pf-name")
    assert pg.input_value("#pf-name") == "Flow Tester" and pg.input_value("#pf-email") == "flow@example.com"
    pg.click("button:has-text('Change password')")
    pg.wait_for_selector("dialog input[type=password]")
    fields = pg.locator("dialog input[type=password]")
    fields.nth(0).fill("password-123")
    fields.nth(1).fill("new-password-456")
    if fields.count() > 2:
        fields.nth(2).fill("new-password-456")
    pg.click("dialog .btn.primary")
    pg.wait_for_selector("#toasts >> text=/password/i")
    out = make_page()
    sign_in(out, server, "flow_profile", "new-password-456")
    assert out.locator(".home-avatar, .shell").count() >= 1


def test_subscription_prices_switch_between_monthly_and_yearly(server, make_page):
    pg = make_page()
    register(pg, server, "flow_plans", "password-123")
    open_workbench(pg, server)
    pg.goto(server + "/#/subscription")
    pg.wait_for_selector("text=Pick the plan")
    monthly = pg.inner_text("body")
    assert "/ month" in monthly and "Free plan" in monthly
    pg.click("button:has-text('Yearly')")
    pg.wait_for_selector("text=/ year")
    assert pg.inner_text("body") != monthly


def test_admin_setting_is_saved_and_survives_a_reload(server, make_page):
    pg = make_page()
    sign_in(pg, server, "admin", ADMIN_PASSWORD)
    pg.goto(server + "/#/admin")
    pg.locator(".tabs .tab", has_text="Limits").click()
    box = pg.locator("label:has-text('Reasoning rounds per agent') + input, .field:has(label:has-text('Reasoning rounds per agent')) input").first
    box.wait_for()
    box.fill("17")
    pg.locator("button:has-text('Save')").last.click()
    pg.wait_for_selector("#toasts >> text=/saved/i", timeout=8000)
    pg.reload()
    pg.locator(".tabs .tab", has_text="Limits").click()
    pg.wait_for_selector("text=Reasoning rounds per agent")
    assert pg.locator(".field:has(label:has-text('Reasoning rounds per agent')) input").first.input_value() == "17"
    pg.locator(".field:has(label:has-text('Reasoning rounds per agent')) input").first.fill("15")
    pg.locator("button:has-text('Save')").last.click()
    pg.wait_for_selector("#toasts >> text=/saved/i", timeout=8000)


def test_admin_user_list_can_be_searched_and_is_compact(server, make_page, admin_api):
    for n in range(1, 6):
        admin_api.post("/api/auth/register", json={"username": f"findme_{n}", "password": "password-123"}) if False else None
    pg = make_page()
    sign_in(pg, server, "admin", ADMIN_PASSWORD)
    pg.goto(server + "/#/admin")
    pg.locator(".tabs .tab", has_text="Users").click()
    pg.wait_for_selector(".list-tools input")
    total = pg.locator(".list-row").count()
    assert total >= 2 and "user" in pg.inner_text(".list-tools small")
    pg.fill(".list-tools input", "flow_profile")
    shown = pg.locator(".list-row:visible").count()
    assert 1 <= shown < total or total == 1
    pg.fill(".list-tools input", "no-such-person-xyz")
    assert pg.locator(".list-row:visible").count() == 0 and pg.is_visible("text=Nobody matches that")
    sel = pg.locator(".list-row select").first
    assert sel.evaluate("e => e.getBoundingClientRect().width") < 400                       # the plan box is not stretched across the page


def test_admin_tabs_are_all_reachable_without_scrolling_on_a_desktop(server, make_page):
    pg = make_page(1280, 850)
    sign_in(pg, server, "admin", ADMIN_PASSWORD)
    pg.goto(server + "/#/admin")
    pg.wait_for_selector(".tabs .tab")
    assert pg.evaluate("(() => { const t = document.querySelector('.tabs'); return t.scrollWidth <= t.clientWidth + 1; })()")
    assert all(pg.locator(".tabs .tab").nth(i).is_visible() for i in range(pg.locator(".tabs .tab").count()))


def test_build_app_opens_on_the_server_tab_and_names_both_clearly(server, make_page):
    pg = make_page()
    register(pg, server, "flow_build", "password-123")
    open_workbench(pg, server)
    pg.locator(".nav-item", has_text="Build app").click()
    pg.wait_for_selector(".seg")
    assert pg.locator(".seg .btn.primary").inner_text().startswith("App with a server")
    assert "Simple web link" in pg.inner_text(".seg")
