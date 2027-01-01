import os, subprocess, sys, textwrap
import pytest

@pytest.mark.skipif(not sys.platform.startswith("linux") or os.geteuid() != 0, reason="needs Linux and root to switch to an ordinary user")
def test_a_program_run_by_the_server_cannot_read_the_servers_environment():
    """Run as an ordinary user (uid 10001), like the real server: with harden_process() the child cannot read the parent's environment, without it it can."""
    import tempfile, pathlib
    tmp_path = pathlib.Path(tempfile.mkdtemp(dir="/tmp"))
    script = tmp_path / "t.py"
    import inspect
    from llm_agent.security import harden_process
    body = textwrap.dedent("""
        import os, subprocess, sys
        if sys.argv[1] == "hard": assert harden_process()
        code = "import os;print(any(b'SECRETS_MASTER_KEY=CANARY' in e for e in open('/proc/%d/environ' % os.getppid(),'rb').read().split(b'\\\\0')))"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        print(out.stdout.strip() or "DENIED")
    """)
    script.write_text(inspect.getsource(harden_process) + body)
    os.chmod(tmp_path, 0o755); os.chmod(script, 0o644)
    def run(mode):
        r = subprocess.run([sys.executable, str(script), mode], capture_output=True, text=True, user=10001, group=10001,
                           env={"PATH": os.environ["PATH"], "SECRETS_MASTER_KEY": "CANARY"}, cwd=str(tmp_path))
        return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-300:]
    assert run("soft") == "True"          # without the hardening the secret is readable
    assert run("hard") == "DENIED"        # with it the read is refused


def test_a_hosted_process_app_gets_resource_limits_and_its_log_is_kept_small(tmp_path):
    import asyncio, resource
    from llm_agent import hosting
    rt = hosting.ProcessRuntime(tmp_path)
    (tmp_path / "a1").mkdir()
    log = tmp_path / "a1" / "app.log"
    log.write_bytes(b"x" * 25_000_000 + b"LAST-LINE\n")
    assert rt.trim_log("a1") is True and log.stat().st_size == 1_000_000 and log.read_bytes().endswith(b"LAST-LINE\n")
    assert rt.trim_log("a1") is False                                              # small logs are left alone
    assert rt.trim_log("nothing-here") is False

    async def go():
        (tmp_path / "a1" / "start").write_text("python3 -c \"import resource,sys;print(resource.getrlimit(resource.RLIMIT_NOFILE)[0],resource.getrlimit(resource.RLIMIT_CORE)[0],resource.getrlimit(resource.RLIMIT_AS)[0]>>20)\"")
        (tmp_path / "a1" / "src").mkdir(); (tmp_path / "a1" / "data").mkdir()
        log.unlink()
        await rt.start("a1", "x", 9, {}, hosting.Limits(256, 1, ""))
        await rt.procs["a1"].wait()
        return log.read_text().split()
    nofile, core, as_mb = asyncio.run(go())
    assert (nofile, core, as_mb) == ("2048", "0", "1024")                            # 256 MB x 4 of address space, no core dumps


async def test_the_platform_database_is_backed_up_and_only_an_admin_can_download_it(env):
    import io, sqlite3, tarfile, tempfile, pathlib
    user = await env.signup("alice")
    from tests.conftest import ADMIN_PASSWORD
    admin = await env.new_client()
    assert (await admin.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})).status_code == 200
    assert (await user.get("/api/admin/platform-backups")).status_code in (401, 403)
    assert (await user.post("/api/admin/platform-backups")).status_code in (401, 403)
    assert (await admin.get("/api/admin/platform-backups")).json() == {"backups": []}
    made = await admin.post("/api/admin/platform-backups")
    assert made.status_code == 200, made.text
    name = made.json()["made"]["name"]
    assert made.json()["backups"][0]["name"] == name
    got = await admin.get(f"/api/admin/platform-backups/{name}")
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store"
    with tarfile.open(fileobj=io.BytesIO(got.content), mode="r:gz") as t:
        assert sorted(t.getnames()) == ["config.json", "platform.db"]
        d = pathlib.Path(tempfile.mkdtemp()); t.extract("platform.db", d, filter="data")
    con = sqlite3.connect(d / "platform.db")
    live = (await env.orch.db.fetchone("SELECT COUNT(*) n FROM users"))["n"]
    assert live >= 1 and con.execute("SELECT COUNT(*) FROM users").fetchone()[0] == live                # the copy really holds the data, and opens
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    for bad in ("../app.db", "platform-1.tar.gz", "..%2F..%2Fetc%2Fpasswd", "x"):
        assert (await admin.get(f"/api/admin/platform-backups/{bad}")).status_code in (404, 422)
    assert (await user.get(f"/api/admin/platform-backups/{name}")).status_code in (401, 403)
    from llm_agent import platform_backup
    for _ in range(9):                                                                                    # only the newest 7 are kept
        d = platform_backup.folder(env.orch.db.path)
        src = d / name
        (d / f"platform-2020010{_ + 1}-000000.tar.gz").write_bytes(src.read_bytes())
    assert platform_backup.prune(env.orch.db.path) == 3 and len(platform_backup.listing(env.orch.db.path)) == 7


async def test_admin_can_reset_a_forgotten_password_and_it_signs_the_user_out(env):
    from tests.conftest import ADMIN_PASSWORD
    alice = await env.signup("alice")
    admin = await env.new_client()
    await admin.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    assert (await alice.post("/api/admin/users/alice/reset-password")).status_code in (401, 403)       # users cannot reset anyone
    assert (await admin.post("/api/admin/users/nobody/reset-password")).status_code == 404
    assert (await admin.post("/api/admin/users/..%2Fx/reset-password")).status_code in (404, 405, 422)
    r = await admin.post("/api/admin/users/alice/reset-password")
    assert r.status_code == 200 and len(r.json()["password"]) >= 12
    temp = r.json()["password"]
    assert (await alice.get("/api/sessions")).status_code == 401                                          # signed out on every device
    fresh = await env.new_client()
    assert (await fresh.post("/api/auth/login", json={"username": "alice", "password": "password-123"})).status_code in (400, 401, 403)        # the old one is dead
    ok = await fresh.post("/api/auth/login", json={"username": "alice", "password": temp})
    assert ok.status_code == 200, ok.text
    logs = (await admin.get("/api/admin/audit")).text if (await admin.get("/api/admin/audit")).status_code == 200 else ""
    assert temp not in logs                                                                              # the new password is never written to the audit log


async def test_admin_is_told_when_the_server_is_not_isolated(env, monkeypatch):
    from tests.conftest import ADMIN_PASSWORD
    admin = await env.new_client()
    await admin.post("/api/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD})
    env.settings.update({"hosting_runtime": "process"})
    w = (await admin.get("/api/admin/stats")).json()["warnings"]
    assert any("plain processes" in x for x in w)
    env.settings.update({"hosting_runtime": "off"})
    w = (await admin.get("/api/admin/stats")).json()["warnings"]
    assert not any("plain processes" in x for x in w)
