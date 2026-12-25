"""Try a running web app the way a customer does: follow its links, click its main buttons and submit its forms with sample data, and report what breaks.

app_look only measures how the pages are drawn. A page can be drawn perfectly and still have an "Add to cart" button that does nothing, a sign-up form whose
request answers 500, or a product link that leads to a missing page. This finds those: script errors, requests that fail (404, 405, 5xx), links to pages that
do not exist, and controls that react to a click with nothing at all (no request, no change on the page, no new address).

It only ever runs on a throwaway copy of the project (made by the caller), because it really submits forms. Sample data is made up; nothing leaves the machine
(requests to other sites are blocked). Pages behind a login are tried too when a sign-up or sign-in form worked.
"""
import re
from typing import Any, Dict, List

SAFE = re.compile(r"add|cart|bag|basket|view|detail|open|next|prev|more|show|search|filter|sort|menu|tab|buy|order|book|reserve|continue|apply|select|choose|quantity|plus|wishlist|"
                  r"like|save|log ?in|sign ?in|sign ?up|register|create|submit|send|checkout|subscribe|\+", re.I)
AVOID = re.compile(r"delete|remove|clear|log ?out|sign ?out|cancel|reset|unsubscribe|close|deactivate|✕|×|\bpay\b", re.I)
SAMPLE = {"email": "tester@example.com", "password": "Test-pass-123", "tel": "9876543210", "number": "2", "url": "https://example.com", "date": "2030-01-15",
          "time": "10:30", "datetime-local": "2030-01-15T10:30", "search": "test"}
BY_NAME = [(r"e-?mail", "tester@example.com"), (r"pass", "Test-pass-123"), (r"phone|mobile|tel", "9876543210"), (r"first", "Test"), (r"last|surname", "Customer"),
           (r"name", "Test Customer"), (r"zip|pin|postal", "560001"), (r"address|street", "12 Test Street"), (r"city|town", "Bengaluru"), (r"qty|quantity|count|amount", "2")]
REAL_ERRORS = (404, 405, 500, 501, 502, 503)          # 400/401/403/409/422 are normal answers to made-up sample data


def _name(el: Dict[str, Any]) -> str:
    return (el.get("text") or el.get("label") or el.get("id") or el.get("cls") or el.get("tag") or "a control")[:40].strip()


INIT = """() => { window.__wbMut = 0; new MutationObserver((m) => { window.__wbMut += m.length; }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true }); }"""
CANDIDATES = """() => {
  const vis = (n) => { const r = n.getBoundingClientRect(), c = getComputedStyle(n); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none' && !n.disabled; };
  const out = [];
  document.querySelectorAll('button, [role=button], input[type=button], a[href^="#"], a:not([href]), .btn, [onclick]').forEach((n, i) => {
    if (!vis(n) || n.closest('form') && (n.type === 'submit' || n.tagName === 'BUTTON' && !n.getAttribute('type'))) return;
    const text = (n.innerText || n.value || n.getAttribute('aria-label') || n.title || '').trim().replace(/\\s+/g, ' ');
    out.push({ i, text: text.slice(0, 60), tag: n.tagName.toLowerCase(), id: n.id || '', cls: typeof n.className === 'string' ? n.className.split(' ')[0] : '' });
  });
  return out;
}"""
FORMS = """() => [...document.forms].map((f, i) => ({ i, visible: f.getBoundingClientRect().width > 0 && getComputedStyle(f).display !== 'none',
  action: f.getAttribute('action') || '', text: (f.querySelector('[type=submit], button') ? (f.querySelector('[type=submit], button').innerText || f.querySelector('[type=submit], button').value || '') : '').trim().slice(0, 40),
  fields: [...f.elements].filter((e) => e.name || e.id).map((e) => ({ name: e.name || e.id, type: (e.type || e.tagName).toLowerCase(), tag: e.tagName.toLowerCase(), options: e.tagName === 'SELECT' ? e.options.length : 0, hidden: e.type === 'hidden' || e.getBoundingClientRect().width === 0 })) }))
  .filter((f) => f.visible && f.fields.length)"""
LINKS = """() => [...new Set([...document.querySelectorAll('a[href]')].map((a) => { try { const u = new URL(a.href, location.href); return u.origin === location.origin && u.pathname !== location.pathname && !u.hash.startsWith('#/') ? u.pathname + u.search : ''; } catch (e) { return ''; } }).filter(Boolean))].slice(0, 12)"""


async def try_app(live: str, per_step_ms: int = 600) -> List[str]:
    """Findings (plain sentences) from trying the running app at `live`. Empty when nothing was wrong."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return []
    from llm_agent.app_look import LAUNCH_ARGS
    findings: List[str] = []

    def add(msg: str) -> None:
        if msg not in findings and len(findings) < 14:
            findings.append("interaction: " + msg)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(args=LAUNCH_ARGS)
        try:
            ctx = await browser.new_context(viewport={"width": 390, "height": 844})
            await ctx.add_init_script(f"({INIT})()")
            page = await ctx.new_page()
            state = {"errors": [], "bad": [], "reqs": 0, "ok_writes": 0}

            async def gate(r):
                u = r.request.url
                if u.startswith(live.rstrip("/")) or u.startswith("data:") or (u.startswith("https://") and r.request.resource_type in ("image", "font", "stylesheet")):
                    return await r.continue_()
                return await r.abort()
            await ctx.route("**/*", gate)
            page.on("pageerror", lambda e: state["errors"].append(str(e)[:140]))
            page.on("console", lambda m: state["errors"].append(m.text[:140]) if m.type == "error" and "Failed to load resource" not in m.text and "favicon" not in m.text else None)
            page.on("request", lambda r: state.__setitem__("reqs", state["reqs"] + 1) if r.resource_type in ("fetch", "xhr", "document") else None)

            def on_response(r):
                req = r.request
                if req.resource_type in ("fetch", "xhr", "document") and r.status in REAL_ERRORS and "favicon" not in r.url:
                    path = r.url[len(live.rstrip("/")):] or "/"
                    state["bad"].append(f"{req.method} {path[:60]} answered {r.status}")
                if req.method in ("POST", "PUT", "PATCH") and r.status < 300:
                    state["ok_writes"] += 1
            page.on("response", on_response)

            async def fresh() -> None:
                await page.goto(live, wait_until="domcontentloaded", timeout=15000)
                await page.wait_for_timeout(500)

            def drain() -> Dict[str, List[str]]:
                got = {"errors": state["errors"][:], "bad": state["bad"][:]}
                state["errors"].clear(), state["bad"].clear()
                return got

            await fresh()
            for e in drain()["errors"][:2]:
                add(f"the first page already shows a script error: {e}")
            for path in await page.evaluate(LINKS):                                            # 1. links: does every page they lead to exist?
                try:
                    resp = await page.goto(live.rstrip("/") + path, wait_until="domcontentloaded", timeout=10000)
                    if resp and resp.status in (404, 405, 500):
                        add(f"the link {path[:60]} leads to a page that does not exist ({resp.status})" if resp.status == 404 else f"the page {path[:60]} fails ({resp.status})")
                except Exception:
                    add(f"the link {path[:60]} did not open")
            drain()

            async def click_pass(label: str) -> None:                                           # 2. buttons: does each react to a click?
                await fresh()
                drain()
                seen = set()
                cands = [c for c in await page.evaluate(CANDIDATES) if SAFE.search(c["text"]) and not AVOID.search(c["text"]) and c["text"] not in seen and not seen.add(c["text"])][:10]
                for c in cands:
                    before = await page.evaluate("[window.__wbMut, location.href]")
                    r0 = state["reqs"]
                    try:
                        await page.evaluate("([i, sel]) => document.querySelectorAll(sel)[i].click()", [c["i"], 'button, [role=button], input[type=button], a[href^="#"], a:not([href]), .btn, [onclick]'])
                    except Exception:
                        continue
                    await page.wait_for_timeout(per_step_ms)
                    got = drain()
                    for e in got["errors"][:1]:
                        add(f"clicking “{_name(c)}”{label} causes a script error: {e}")
                    for b in got["bad"][:1]:
                        add(f"clicking “{_name(c)}”{label} sends a request that fails: {b}")
                    try:
                        after = await page.evaluate("[window.__wbMut, location.href]")
                    except Exception:                                                           # the page navigated away: that is a reaction
                        await fresh()
                        continue
                    if after[0] == before[0] and after[1] == before[1] and state["reqs"] == r0 and not got["errors"]:
                        add(f"“{_name(c)}”{label} does nothing when clicked (no request, no change on the page)")
            await click_pass("")

            wrote = state["ok_writes"]
            await fresh()                                                                        # 3. forms: fill with sample data and send
            forms = await page.evaluate(FORMS)
            for f in forms[:4]:
                try:
                    for fld in f["fields"]:
                        if fld["hidden"] or fld["type"] in ("submit", "button", "hidden", "file", "checkbox", "radio", "reset", "fieldset", "image"):
                            continue
                        val = SAMPLE.get(fld["type"]) or next((v for p, v in BY_NAME if re.search(p, fld["name"], re.I)), "Test")
                        if fld["tag"] == "select":
                            await page.evaluate("([i, n]) => { const s = document.forms[i].elements[n]; if (s && s.options.length > 1 && !s.value) s.selectedIndex = 1; }", [f["i"], fld["name"]])
                        else:
                            await page.evaluate("([i, n, v]) => { const e = document.forms[i].elements[n]; if (e && !e.value) { e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); } }", [f["i"], fld["name"], val])
                    for fld in f["fields"]:
                        if fld["type"] in ("checkbox",):
                            await page.evaluate("([i, n]) => { const e = document.forms[i].elements[n]; if (e && e.required) e.checked = true; }", [f["i"], fld["name"]])
                    before = await page.evaluate("[window.__wbMut, location.href]")
                    r0 = state["reqs"]
                    drain()
                    await page.evaluate("(i) => { const f = document.forms[i], b = f.querySelector('[type=submit], button:not([type=button])'); b ? b.click() : (f.requestSubmit ? f.requestSubmit() : f.submit()); }", f["i"])
                    await page.wait_for_timeout(per_step_ms + 300)
                    got = drain()
                    nm = f["text"] or f["action"] or f"form {f['i'] + 1}"
                    for e in got["errors"][:1]:
                        add(f"submitting the form “{nm}” causes a script error: {e}")
                    for b in got["bad"][:1]:
                        add(f"submitting the form “{nm}” sends a request that fails: {b}")
                    try:
                        after = await page.evaluate("[window.__wbMut, location.href]")
                        invalid = await page.evaluate("(i) => document.forms[i] ? !document.forms[i].checkValidity() : false", f["i"])
                    except Exception:
                        await fresh()
                        continue
                    if after[0] == before[0] and after[1] == before[1] and state["reqs"] == r0 and not got["errors"] and not invalid:
                        add(f"submitting the form “{nm}” does nothing (no request, no change on the page)")
                    await fresh()
                except Exception:
                    await fresh()
            if state["ok_writes"] > wrote:                                                       # 4. something was created (a sign-up?): try the buttons again, now signed in
                await click_pass(" (after the sign-up or sign-in worked)")
        finally:
            await browser.close()
    return findings
