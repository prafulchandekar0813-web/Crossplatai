"""Header and footer chosen by the assistant: items open a page, scroll to a section (anchor) or follow a link."""
import json
from pathlib import Path

import pytest

from llm_agent import app_model, designs


def model():
    m, _ = app_model.apply(app_model.new("Shop", "shop"), [
        {"op": "set_app", "platforms": ["android", "windows"]},
        {"op": "add_page", "id": "offers", "title": "Offers", "icon": "🏷", "tab": True},
        {"op": "add_section", "page": "home", "template": "hero", "title": "Welcome"},
        {"op": "add_section", "page": "home", "template": "info", "lines": ["Open 9-6"], "phone": "+911234567890"},
    ])
    return m


def ids(m, page="home"):
    return [e["id"] for e in m["platforms"]["android"]["pages"][[p["id"] for p in m["platforms"]["android"]["pages"]].index(page)]["elements"]]


def test_anchor_items_need_no_page_of_their_own():
    m = model()
    contact = ids(m)[1]
    m, done = app_model.apply(m, [{"op": "set_chrome", "footer": {"items": [
        {"label": "Home", "icon": "🏠", "page": "home"}, {"label": "Contact", "icon": "✉️", "anchor": contact}, {"label": "Call", "icon": "📞", "link": "tel:+911234567890"}], "text": "© Shop"},
        "header": {"title": "Shop", "logo": "🛍", "items": [{"label": "Offers", "page": "offers"}]}}])
    ch = m["platforms"]["android"]["chrome"]
    assert ch["footer"]["items"][1] == {"label": "Contact", "icon": "✉️", "page": "home", "anchor": contact}      # the page is found from the element
    assert ch["footer"]["items"][2]["link"] == "tel:+911234567890" and ch["footer"]["text"] == "© Shop"
    assert ch["header"]["logo"] == "🛍" and len(ch["header"]["items"]) == 1
    assert not any(p["id"] == "contact" for p in m["platforms"]["android"]["pages"])
    files = app_model.derive(m)
    d = designs.clean(files["ui.android.json"])
    assert d["chrome"]["footer"]["items"][1]["anchor"] == contact


def test_a_chrome_item_pointing_nowhere_is_refused_with_the_available_targets():
    m = model()
    with pytest.raises(app_model.ModelError) as e:
        app_model.apply(m, [{"op": "set_chrome", "footer": {"items": [{"label": "Ghost", "anchor": "nothing-here"}]}}])
    assert "home:" in str(e.value) and "anchor" in str(e.value)
    with pytest.raises(app_model.ModelError):
        app_model.apply(m, [{"op": "set_chrome", "footer": {"items": [{"label": "X", "page": "nope"}]}}])
    with pytest.raises(app_model.ModelError):
        app_model.apply(m, [{"op": "set_chrome"}])


def test_limits_and_unsafe_links_are_dropped():
    d = designs.clean({"pages": [{"id": "home", "elements": []}], "chrome": {"footer": {"items": [{"label": str(i), "link": "https://x.example"} for i in range(9)] + [{"label": "bad", "link": "javascript:alert(1)"}]},
                                                                           "header": {"logo": "javascript:alert(1)", "items": [{"label": str(i), "link": "https://x.example"} for i in range(9)]}}})
    assert len(d["chrome"]["footer"]["items"]) == 5 and len(d["chrome"]["header"]["items"]) == 4 and d["chrome"]["header"]["logo"] == ""
    assert all("javascript" not in json.dumps(i) for i in d["chrome"]["footer"]["items"])


def test_no_chrome_means_the_old_behaviour():
    d = designs.clean({"pages": [{"id": "home", "tab": True, "elements": []}]})
    assert "chrome" not in d


RENDER = Path(__file__).resolve().parent.parent / "llm_agent" / "web_ui" / "design" / "render.js"


def test_header_footer_and_anchor_work_in_a_real_browser(tmp_path):
    sync = pytest.importorskip("playwright.sync_api")
    m = model()
    contact = ids(m)[1]
    m, _ = app_model.apply(m, [{"op": "set_chrome", "header": {"title": "Shop", "items": [{"label": "Offers", "page": "offers"}]},
                                "footer": {"items": [{"label": "Home", "icon": "🏠", "page": "home"}, {"label": "Contact", "icon": "✉️", "anchor": contact}], "text": "© Shop"}}])
    design = designs.clean(app_model.derive(m)["ui.android.json"])
    page = tmp_path / "t.html"
    page.write_text('<meta name="viewport" content="width=device-width"><div id="r" style="height:600px;width:390px"></div><script src="render.js"></script>'
                    f'<script>window.nav=[];window.D={json.dumps(design)};WB.render(document.getElementById("r"),D,"home",{{platform:"android",go:(id)=>window.nav.push(id)}});</script>')
    (tmp_path / "render.js").write_text(RENDER.read_text())
    with sync.sync_playwright() as pw:
        try:
            b = pw.chromium.launch()
        except Exception:
            pytest.skip("no browser available")
        pg = b.new_page(viewport={"width": 390, "height": 700})
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.goto(f"file://{page}")
        pg.wait_for_selector(".wb-tabs")
        assert [t.strip() for t in pg.locator(".wb-hnav button").all_inner_texts()] == ["Offers"]
        assert pg.locator(".wb-tabs button").count() == 2 and "© Shop" in pg.locator(".wb-fline").inner_text()
        assert pg.locator(".wb-top .wb-title").inner_text() == "Shop"
        pg.locator(".wb-tabs button", has_text="Contact").click()
        pg.wait_for_timeout(700)
        assert pg.evaluate("window.nav.length") == 0                       # an anchor stays on the page: no page change
        pg.locator(".wb-hnav button").click()
        assert pg.evaluate("window.nav") == ["offers"]
        assert not errs, errs
        b.close()
