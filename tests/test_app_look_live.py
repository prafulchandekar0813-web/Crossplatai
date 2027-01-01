"""app_look on a running hand-written app: loaded over HTTP at several widths, nothing else on the network is reachable."""
import http.server
import threading

import pytest

from llm_agent import app_look

PAGE = b"<!doctype html><html><head><meta name=viewport content='width=device-width'></head><body><h1>Shop</h1><div style='width:900px;height:20px'>wide</div></body></html>"


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(PAGE))); self.end_headers(); self.wfile.write(PAGE)

    def log_message(self, *a):
        pass


async def test_a_running_app_is_looked_at_over_http():
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        res = await app_look.look_html(None, live=f"http://127.0.0.1:{srv.server_port}/")
    finally:
        srv.shutdown()
    if not res["available"]:
        pytest.skip("no browser in this environment")
    assert any("sticks out" in f or "sideways" in f for f in res["findings"]), res
