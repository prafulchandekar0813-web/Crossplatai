"""The public Home page settings: defaults, validation, who may edit, and that edits reach everyone."""
import copy

import pytest

from llm_agent import site as S


def test_defaults_are_valid_and_complete():
    d = S.clean(copy.deepcopy(S.DEFAULTS))
    assert d["brand"]["name"] == "Crossplatai" and d["hero"]["button"] == "Build"
    assert any(i.get("children") for i in d["nav"])                           # a dropdown ships by default
    slugs = {p["slug"] for p in d["pages"]}
    assert all(i["to"][5:] in slugs for i in d["nav"] if i.get("to", "").startswith("page:"))


def test_docs_sit_between_product_and_about_and_every_page_has_text():
    d = S.clean(copy.deepcopy(S.DEFAULTS))
    assert [n["label"] for n in d["nav"]] == ["Home", "Product", "Docs", "About"]
    docs = next(n for n in d["nav"] if n["label"] == "Docs")
    assert len(docs["children"]) >= 4
    pages = {p["slug"]: p for p in d["pages"]}
    assert all(len(p["body"]) > 250 for p in pages.values())                    # nothing is a placeholder
    assert all(c["to"][5:] in pages for c in docs["children"])
    assert "# What it is not" in pages["about"]["body"]                          # About says what the product is not, too


@pytest.mark.parametrize("bad,why", [
    ({"nav": [{"label": "x", "to": "javascript:alert(1)"}]}, "not allowed"),
    ({"nav": [{"label": "x", "to": "data:text/html,<b>"}]}, "not allowed"),
    ({"nav": [{"label": "x", "to": "page:nope"}]}, "does not exist"),
    ({"pages": [{"slug": "admin", "title": "t", "body": ""}]}, "must be lowercase"),
    ({"pages": [{"slug": "a", "title": "t"}, {"slug": "a", "title": "u"}]}, "used twice"),
    ({"nav": [{"label": "", "to": "home"}]}, "cannot be empty"),
    ({"nav": [{"label": str(i), "to": "home"} for i in range(9)]}, "At most"),
])
def test_bad_edits_are_refused_with_a_reason(bad, why):
    raw = copy.deepcopy(S.DEFAULTS)
    raw.update(bad)
    with pytest.raises(S.SiteError) as e:
        S.clean(raw)
    assert why in " ".join(e.value.problems)


def test_store_saves_atomically_survives_restart_and_resets(tmp_path):
    store = S.SiteStore(tmp_path / "site.json")
    assert store.get()["brand"]["name"] == "Crossplatai"
    raw = copy.deepcopy(S.DEFAULTS)
    raw["brand"]["name"] = "  My   Studio "
    raw["nav"].append({"label": "Docs", "to": "https://example.com/docs"})
    assert store.save(raw)["brand"]["name"] == "My Studio"                     # whitespace tidied
    again = S.SiteStore(tmp_path / "site.json").get()
    assert again["brand"]["name"] == "My Studio" and again["nav"][-1]["to"] == "https://example.com/docs"
    (tmp_path / "site.json").write_text("{not json")
    assert S.SiteStore(tmp_path / "site.json").get()["brand"]["name"] == "Crossplatai"   # a damaged file falls back to the defaults
    assert store.reset()["brand"]["name"] == "Crossplatai" and not (tmp_path / "site.json").exists()


async def test_everyone_reads_it_but_only_the_admin_edits_it(env):
    anon = await env.new_client()
    boot = (await anon.get("/api/bootstrap")).json()
    assert boot["user"] is None and boot["site"]["brand"]["name"] == "Crossplatai"       # the Home page needs no account
    user = await env.signup("sitereader")
    assert (await user.put("/api/admin/site", json=boot["site"])).status_code == 403
    assert (await anon.put("/api/admin/site", json=boot["site"])).status_code in (401, 403)
    admin = await env.new_client()
    assert (await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})).status_code == 200
    got = (await admin.get("/api/admin/site")).json()
    assert got["limits"]["nav"] == S.MAX_NAV
    site = got["site"]
    site["brand"]["tagline"] = "Build with AI"
    site["nav"].append({"label": "Contact", "to": "mailto:hello@example.com"})
    assert (await admin.put("/api/admin/site", json=site)).status_code == 200
    seen = (await anon.get("/api/bootstrap")).json()["site"]
    assert seen["brand"]["tagline"] == "Build with AI" and seen["nav"][-1]["to"] == "mailto:hello@example.com"
    site["nav"][0]["to"] = "javascript:alert(1)"
    r = await admin.put("/api/admin/site", json=site)
    assert r.status_code == 422 and "not allowed" in r.json()["error"]
    assert (await anon.get("/api/bootstrap")).json()["site"]["nav"][0]["to"] == "home"   # the refused edit changed nothing
    assert (await admin.post("/api/admin/site/reset")).json()["site"]["brand"]["tagline"] == "AI app builder"
