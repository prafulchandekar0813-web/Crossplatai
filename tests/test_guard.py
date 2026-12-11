"""Security log, real visitor address, blocking, approximate location."""
from llm_agent.guard import Geo, client_ip
from tests.conftest import ADMIN_PASSWORD


def test_client_ip_ignores_what_the_visitor_wrote():
    h = {"x-forwarded-for": "1.2.3.4, 8.8.8.8"}          # visitor claimed 1.2.3.4; the platform's proxy appended the real 8.8.8.8
    assert client_ip(h, "10.0.0.1", 1) == "8.8.8.8"
    assert client_ip(h, "10.0.0.1", 0) == "10.0.0.1"      # no proxy in front: the header is not trusted at all
    assert client_ip({"x-forwarded-for": "not-an-ip"}, "10.0.0.1", 1) == "10.0.0.1"
    assert client_ip({}, "", 1) == "unknown"


class FakeReader:
    def get(self, ip):
        return {"city": {"names": {"en": "Pune"}}, "subdivisions": [{"names": {"en": "Maharashtra"}}], "country": {"iso_code": "IN", "names": {"en": "India"}},
                "location": {"latitude": 18.5196, "longitude": 73.8553, "accuracy_radius": 50}}


def test_location_is_approximate_and_honest_when_unavailable():
    g = Geo(reader=FakeReader())
    r = g.lookup("8.8.8.8")
    assert r["place"] == "Pune, Maharashtra, India" and r["approximate"] is True and r["latitude"] == 18.5196
    assert g.lookup("192.168.1.5")["place"] == "local or private network"
    none = Geo(path="/nonexistent")
    assert none.lookup("8.8.8.8")["place"] == "location not available" and "GeoLite2" in none.note


async def admin_client(env):
    c = await env.new_client()
    r = await c.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert r.status_code == 200
    return c


async def test_failed_attempts_are_logged_with_the_real_address_and_can_be_blocked(env):
    env.orch.guard.hops = 1
    evil = {"x-forwarded-for": "6.6.6.6, 8.8.8.8"}
    c = await env.new_client()
    assert (await c.post("/api/auth/login", json={"username": "admin", "password": "nope-nope"}, headers=evil)).status_code == 401
    await env.signup("mallory")
    m = await env.new_client()
    await m.post("/api/auth/login", json={"username": "mallory", "password": "password-123"}, headers=evil)
    assert (await m.get("/api/admin/config", headers=evil)).status_code == 403
    assert (await m.get("/api/admin/security")).status_code == 403            # users cannot read the log

    import asyncio
    await asyncio.sleep(0.05)
    a = await admin_client(env)
    d = (await a.get("/api/admin/security")).json()
    g = next(x for x in d["groups"] if x["ip"] == "8.8.8.8")
    assert not any(x["ip"] == "6.6.6.6" for x in d["groups"])               # the forged address never appears
    assert "admin_login_failed" in g["kinds"] and "admin_denied" in g["kinds"] and "mallory" in g["users"]
    assert g["location"]["place"]                                            # says where, or that it cannot

    assert (await a.post("/api/admin/security/block", json={"ip": "8.8.8.8", "hours": 0})).status_code == 200
    r = await c.get("/api/bootstrap", headers=evil)
    assert r.status_code == 403 and "blocked" in r.json()["error"]
    assert (await c.get("/api/health", headers=evil)).status_code == 200
    assert (await a.post("/api/admin/security/block", json={"ip": "127.0.0.1"})).status_code == 400    # own address
    assert (await a.post("/api/admin/security/block", json={"ip": "not an ip"})).status_code == 400
    assert (await a.post("/api/admin/security/unblock", json={"ip": "8.8.8.8"})).status_code == 200
    assert (await c.get("/api/bootstrap", headers=evil)).status_code == 200


async def test_many_failures_from_one_address_block_it_even_with_changing_usernames(env):
    env.orch.guard.hops = 1
    h = {"x-forwarded-for": "7.7.7.7"}
    c = await env.new_client()
    for i in range(25):
        await c.post("/api/auth/login", json={"username": f"user{i}", "password": "wrong-pass"}, headers=h)
    import asyncio
    await asyncio.sleep(0.2)
    assert (await c.get("/api/bootstrap", headers=h)).status_code == 403
    assert env.orch.guard.is_blocked("7.7.7.7")


async def test_reading_outside_the_workspace_is_logged(env):
    c = await env.signup("nosy")
    r = await c.get("/api/workspace/file", params={"path": "../../etc/passwd"})
    assert r.status_code in (400, 404)
    import asyncio
    await asyncio.sleep(0.05)
    d = await env.orch.guard.report(1)
    assert any("path_escape" in g["kinds"] and "nosy" in g["users"] for g in d["groups"])
