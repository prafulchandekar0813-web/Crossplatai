#!/usr/bin/env python3
"""Smoke test for a deployed LLM Agent workbench. Standard library only.

    python smoke_test.py https://your-app.onrender.com
    python smoke_test.py https://your-app.onrender.com --lockout     (also tries wrong logins until blocked)

It never needs the admin password. It checks that the site is up, that strangers get nothing private,
that the security headers are set, and that repeated wrong logins get stopped. Paste the whole output back.
--lockout makes ~30 wrong sign-in attempts for a made-up user name, so your own address may be blocked for
an hour afterwards: unblock it in Admin > Security if that happens."""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

base = next((a for a in sys.argv[1:] if a.startswith("http")), "").rstrip("/")
if not base:
    sys.exit(__doc__)
results = []


def call(method, path, body=None, headers=None):
    req = urllib.request.Request(base + path, method=method, headers={"User-Agent": "smoke-test", **(headers or {})},
                                 data=None if body is None else json.dumps(body).encode())
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, dict(r.headers), r.read(200000)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(200000)
    except Exception as e:                                                      # network failure
        return 0, {}, str(e).encode()


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{detail}]" if detail and not ok else ""))


def info(name, detail):
    print("INFO  " + name + f"   [{detail}]")


print(f"Testing {base}\n")
# 1. up
st, hd, body = call("GET", "/api/health")
if st == 0:                                                                     # Render free instances sleep: retry once
    time.sleep(20)
    st, hd, body = call("GET", "/api/health")
check("health check answers 200", st == 200, f"status {st}: {body[:120]!r}")
st, hd, body = call("GET", "/")
check("home page loads", st == 200 and b"<div id=\"app\"" in body, f"status {st}")
h = {k.lower(): v for k, v in hd.items()}
for hname in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy"):
    check(f"header {hname} is set", hname in h, "missing")
if base.startswith("https://"):
    info("HSTS", h.get("strict-transport-security", "not set (Render does not add it by itself)"))

# 2. strangers get nothing private
private = [("GET", "/api/sessions"), ("GET", "/api/memory"), ("GET", "/api/knowledge"), ("GET", "/api/apps"),
           ("GET", "/api/admin/config"), ("GET", "/api/admin/users"), ("GET", "/api/admin/security"), ("GET", "/api/admin/stats"),
           ("GET", "/api/admin/system-report"), ("GET", "/api/admin/hosting"), ("GET", "/api/admin/apps"), ("GET", "/api/admin/repos"),
           ("GET", "/api/admin/build-repo.zip"), ("GET", "/api/sessions/abc/messages"), ("GET", "/api/runs/1/events"),
           ("PUT", "/api/admin/config"), ("POST", "/api/admin/prune"), ("DELETE", "/api/admin/users/someone"),
           ("POST", "/api/admin/security/block"), ("POST", "/api/apps/manage/overview"), ("POST", "/api/apps/manage/hosting/logs"),
           ("POST", "/api/apps/manage/admin-session"), ("POST", "/api/apps/manage/publish")]
for m, path in private:
    st, _, body = call(m, path, {} if m != "GET" else None)
    check(f"stranger refused: {m} {path}", st in (401, 403, 404, 405, 422) and b"\"password" not in body.lower(), f"status {st}")
st, _, _ = call("POST", "/api/apps/manage/overview", headers={"X-App-Id": "aaaaaaaaaa", "X-App-Password": "wrong-wrong"})
check("wrong App ID and password refused", st in (401, 403, 404), f"status {st}")
st, _, _ = call("GET", "/admin-app/nope/forged.token/")
check("forged app-admin link refused", st in (401, 403, 404), f"status {st}")
st, _, _ = call("GET", "/live/doesnotexist/")
check("unknown app address gives 404", st == 404, f"status {st}")
for p in ("/.env", "/config.json", "/data/", "/../../etc/passwd", "/%2e%2e/%2e%2e/etc/passwd", "/api/../server.py"):
    st, _, body = call("GET", p)
    check(f"no file leak: {p}", b"root:" not in body and b"OPENAI" not in body and b"password_hash" not in body, f"status {st}")

# 3. forged proxy headers must not let someone dodge the login limit
if "--lockout" in sys.argv:
    print("\nWrong-login lockout (about 30 attempts)...")
    who = "nobody-" + uuid.uuid4().hex[:8]
    codes = []
    for i in range(30):
        st, _, _ = call("POST", "/api/auth/login", {"username": who, "password": "wrong-password-%d" % i},
                        {"X-Forwarded-For": f"203.0.113.{i + 1}"})              # a different fake address each time
        codes.append(st)
        if st in (403, 429):
            break
    check("repeated wrong logins are stopped (even with forged X-Forwarded-For)", any(c in (403, 429) for c in codes), f"codes {codes}")
    st, _, _ = call("POST", "/api/auth/login", {"username": "admin", "password": "definitely-wrong"})
    info("admin login after the burst", f"status {st} (429 or 403 means this address is now blocked)")
else:
    info("lockout test skipped", "add --lockout to run it")

print(f"\n{sum(results)} of {len(results)} checks passed.")
sys.exit(0 if all(results) else 1)
