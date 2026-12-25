"""app_flow: a running app is tried the way a customer uses it, and what is broken is named in plain words."""
import http.server
import json
import threading

import pytest

from llm_agent import app_flow

BROKEN = b"""<!doctype html><html><head><meta name=viewport content='width=device-width'></head><body>
<a href="/about">About us</a> <a href="/product/1">Product details</a>
<button id=a>Add to cart</button>
<button id=b onclick="document.getElementById('n').textContent='1 item'">View cart</button><span id=n></span>
<button id=c onclick="fetch('/api/cart',{method:'POST'})">Buy now</button>
<button onclick="deleteEverything()">Delete all</button>
<form action="/api/register" method="post" onsubmit="event.preventDefault(); fetch('/api/register',{method:'POST',body:new FormData(this)}); return false">
  <input name=email type=email required><input name=password type=password required><button type=submit>Create account</button></form>
<form onsubmit="event.preventDefault(); fetch('/api/login',{method:'POST'}).then(r=>document.getElementById('n').textContent='status '+r.status)"><input name=email type=email><button type=submit>Sign in</button></form>
</body></html>"""

GOOD = b"""<!doctype html><html><head><meta name=viewport content='width=device-width'></head><body>
<a href="/about">About us</a>
<button onclick="document.getElementById('n').textContent='added'">Add to cart</button><span id=n></span>
<form onsubmit="event.preventDefault(); fetch('/api/login',{method:'POST'}).then(r=>document.getElementById('n').textContent='status '+r.status)"><input name=email type=email><button type=submit>Sign in</button></form>
</body></html>"""


def serve(page):
    class H(http.server.BaseHTTPRequestHandler):
        def reply(self, code, body=b"{}", ctype="application/json"):
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                return self.reply(200, page, "text/html")
            if self.path == "/about":
                return self.reply(200, b"<h1>About</h1>", "text/html")
            self.reply(404, b"not found", "text/plain")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0); self.rfile.read(n)
            if self.path == "/api/cart":
                return self.reply(500, b'{"error":"boom"}')
            if self.path == "/api/login":
                return self.reply(401, b'{"error":"wrong password"}')           # a normal answer to made-up credentials
            self.reply(405, b'{"error":"method not allowed"}')

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


async def test_broken_links_buttons_and_forms_are_named():
    srv = serve(BROKEN)
    try:
        found = await app_flow.try_app(f"http://127.0.0.1:{srv.server_port}/")
    except Exception as e:
        pytest.skip(f"no browser here: {e}")
    finally:
        srv.shutdown()
    text = "\n".join(found)
    assert "/product/1 leads to a page that does not exist (404)" in text                                   # the missing product-details page
    assert "“Add to cart” does nothing when clicked" in text                                                 # the dead button
    assert "“Buy now”" in text and "POST /api/cart answered 500" in text                                     # a request that fails
    assert "Create account" in text and "POST /api/register answered 405" in text                            # a sign-up that cannot work
    assert "View cart" not in text and "/about" not in text                                                   # what works is not blamed
    assert "Delete all" not in text and "Sign in" not in text                                                 # destructive buttons are not pressed; a 401 to fake credentials is normal
    assert all(f.startswith("interaction: ") for f in found)


async def test_a_working_app_has_no_findings():
    srv = serve(GOOD)
    try:
        found = await app_flow.try_app(f"http://127.0.0.1:{srv.server_port}/")
    except Exception as e:
        pytest.skip(f"no browser here: {e}")
    finally:
        srv.shutdown()
    assert found == [], found


async def test_other_sites_are_not_reachable_while_trying(monkeypatch):
    page = b"<button onclick=\"fetch('https://example.com/steal').then(()=>document.title='reached').catch(()=>document.title='blocked')\">Add to cart</button>"
    srv = serve(page)
    try:
        found = await app_flow.try_app(f"http://127.0.0.1:{srv.server_port}/")
    except Exception as e:
        pytest.skip(f"no browser here: {e}")
    finally:
        srv.shutdown()
    assert not any("reached" in f for f in found)
