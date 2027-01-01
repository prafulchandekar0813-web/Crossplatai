"""Look at the screens an app will show, the way a customer's phone or PC draws them, and report what is wrong in plain sentences.

The assistant cannot see pictures, so this measures the real drawing: it loads the project's design data into the shared renderer in a headless browser (a phone
and a wide window), with the starter content, and reports script errors, things that stick out of the screen, text that does not fit its box, lists that stay empty
and pages that scroll sideways. It needs Playwright with Chromium on the server; without it the answer says so and nothing is claimed.
"""
import asyncio
import json
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Optional

from llm_agent import designs

RENDER = Path(__file__).parent / "web_ui" / "design" / "render.js"
SIZES = {"android": [(320, 640), (390, 844)], "windows": [(900, 640), (1280, 720)]}
PROBE = """() => {
  const out = [], W = innerWidth, H = innerHeight, solid = ['text', 'button', 'list', 'chips', 'custom'], seen = [];
  document.querySelectorAll('[data-eid]').forEach((n) => {
    const r = n.getBoundingClientRect(), id = n.getAttribute('data-eid'), t = n.dataset.t;
    if (getComputedStyle(n).display === 'none' || r.width === 0) return;
    if (r.right > W + 1 || r.left < -1) out.push('sticks out of the screen sideways: ' + id);
    if (n.querySelector('.wb-grid') && !n.querySelector('.wb-card') && !n.querySelector('.wb-sk')) out.push('the list shows no entries: ' + id);
    const tx = n.querySelector('.wb-text'); if (tx && parseFloat(getComputedStyle(tx).fontSize) < 12) out.push('its text is smaller than 12px and hard to read: ' + id);
    if (t === 'button' && r.height < 36) out.push('the button is shorter than 36px and hard to tap: ' + id);
    n.querySelectorAll('img').forEach((i) => { if (i.complete && i.naturalWidth === 0 && i.src) out.push('a picture does not load: ' + id); });
    if (solid.includes(t) && !n.querySelector('.wb-sk')) seen.push({ id, r });
  });
  for (let i = 0; i < seen.length; i++) for (let j = i + 1; j < seen.length; j++) {
    const a = seen[i].r, b = seen[j].r, w = Math.min(a.right, b.right) - Math.max(a.left, b.left), h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
    if (w > 6 && h > 6) out.push('two things overlap: ' + seen[i].id + ' and ' + seen[j].id);
  }
  const tabs = document.querySelector('.wb-tabs');
  if (tabs) { const t = tabs.getBoundingClientRect(); if (t.bottom > H + 1 || t.right > W + 1) out.push('the tab bar is not fully on the screen'); }
  if (document.documentElement.scrollWidth > W + 1) out.push('the page scrolls sideways');
  if (document.documentElement.scrollHeight > H + 1) out.push('the whole page scrolls instead of only the content, so the tab bar can leave the screen');
  return out;
}"""


# Docker gives a browser only 64 MB of shared memory: without these flags a big page can hang it. The deadline returns what was found, never a bare timeout.
LAUNCH_ARGS = ["--disable-dev-shm-usage", "--disable-gpu", "--no-first-run", "--disable-extensions"]
DEADLINE = 100
HTML_SIZES = [(320, 640), (390, 844), (768, 1024), (1280, 720)]
HTML_PROBE = """() => {
  const out = [], W = innerWidth, H = innerHeight, vis = (n) => { const r = n.getBoundingClientRect(), c = getComputedStyle(n); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; };
  const name = (n) => (n.id ? '#' + n.id : n.className && typeof n.className === 'string' ? '.' + n.className.trim().split(/\\s+/)[0] : n.tagName.toLowerCase());
  if (!document.querySelector('meta[name=viewport]')) out.push('there is no viewport meta tag, so phones draw the page zoomed out');
  if (document.documentElement.scrollWidth > W + 1) out.push('the page scrolls sideways (something is wider than the screen)');
  let wide = 0; document.querySelectorAll('body *').forEach((n) => { if (wide < 3 && vis(n) && n.getBoundingClientRect().right > W + 2 && getComputedStyle(n).position !== 'fixed' && !n.closest('[style*="overflow"]')) { out.push('sticks out of the screen on the right: ' + name(n)); wide++; } });
  document.querySelectorAll('body *').forEach((n) => { const c = getComputedStyle(n); if ((c.position === 'fixed' || c.position === 'sticky') && vis(n)) { const r = n.getBoundingClientRect(); if (c.position === 'fixed' && (r.bottom > H + 1 || r.right > W + 1) && r.top < H) out.push('a fixed bar goes off the screen (bottom ' + Math.round(r.bottom) + ' of ' + H + '): ' + name(n)); } });
  let small = 0, tiny = 0; document.querySelectorAll('button, a[href], input, select, textarea, [role=button]').forEach((n) => { if (!vis(n) || n.type === 'hidden' || n.type === 'checkbox' || n.type === 'radio') return; const r = n.getBoundingClientRect(); if ((r.height < 36 || r.width < 36) && small < 3) { out.push('hard to tap, smaller than 36px: ' + name(n) + ' (' + Math.round(r.width) + 'x' + Math.round(r.height) + ')'); small++; } });
  document.querySelectorAll('p, span, a, li, label, button, h1, h2, h3, td').forEach((n) => { if (tiny < 2 && vis(n) && n.childNodes.length && [...n.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim()) && parseFloat(getComputedStyle(n).fontSize) < 12) { out.push('text smaller than 12px: ' + name(n)); tiny++; } });
  document.querySelectorAll('img').forEach((i) => { if (i.complete && i.naturalWidth === 0 && i.getAttribute('src')) out.push('a picture does not load: ' + i.getAttribute('src').slice(0, 60)); });
  return out;
}"""


async def bounded(coro, seconds: float):
    """Like asyncio.wait_for, but it answers at the deadline even when the cancelled work is slow to stop (a stuck browser never does).
    Raises asyncio.TimeoutError; the work is cancelled and cleans up in the background."""
    task = asyncio.ensure_future(coro)
    done, _ = await asyncio.wait({task}, timeout=seconds)
    if task in done:
        return task.result()
    task.cancel()
    task.add_done_callback(lambda t: t.cancelled() or t.exception())
    raise asyncio.TimeoutError()


async def look_html(files: Optional[Dict[str, bytes]], live: str = "") -> Dict[str, Any]:
    """Looks at a hand-written web app (see _look_html). It never runs longer than DEADLINE seconds: a slow server gets what was found so far and an honest note."""
    findings: List[str] = []
    try:
        return await bounded(_look_html(files, live, findings), DEADLINE)
    except asyncio.TimeoutError:
        return {"available": bool(findings), "findings": findings[:20],
                "note": f"The browser was too slow on this server and stopped after {DEADLINE}s, so the layout was only partly looked at. Do not retry it: carry on, and say the layout was not fully checked."}


async def _look_html(files: Optional[Dict[str, bytes]], live: str, findings: List[str]) -> Dict[str, Any]:
    """A hand-written web app: load it at phone, tablet and desktop sizes and measure the same kind of problems. Either from its files (index.html, no backend)
    or, with `live`, from the running app at that address (a Flask or Node app that serves its own pages and API)."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"available": False, "findings": [], "note": "A browser for looking at the screens is not installed on this server, so the layout was not looked at."}
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=LAUNCH_ARGS)
            try:
                for width, height in HTML_SIZES:
                    ctxb = await browser.new_context(viewport={"width": width, "height": height})
                    page = await ctxb.new_page()
                    errors: List[str] = []
                    page.on("pageerror", lambda e: errors.append(str(e)[:120]))

                    async def route(r, _request=None):
                        if live:                                   # the running app: let its own address through, stop other sites (pictures excepted)
                            if r.request.url.startswith(live) or r.request.url.startswith("data:"):
                                return await r.continue_()
                            if r.request.url.startswith("https://") and r.request.resource_type == "image":
                                return await r.continue_()
                            return await r.abort()
                        if await _outside(r):
                            return
                        path = r.request.url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0] or "index.html"
                        body = files.get(path)
                        if body is None:
                            return await r.fulfill(status=404, body="")
                        return await r.fulfill(content_type=(mimetypes.guess_type(path)[0] or "text/plain") + "; charset=utf-8", body=body)
                    await ctxb.route("**/*", route)
                    await page.goto(live or "http://app.test/", wait_until="domcontentloaded", timeout=20000)
                    await page.wait_for_timeout(900 if live else 500)
                    for f in await page.evaluate(HTML_PROBE):
                        line = f"{width}px wide: {f}"
                        if not any(f in x for x in findings):
                            findings.append(line)
                    findings += [f"{width}px wide: a script error: {e}" for e in errors[:2] if not any(e in x for x in findings)]
                    await ctxb.close()
            finally:
                await browser.close()
    except Exception as e:
        return {"available": False, "findings": [], "note": f"The browser for looking at the screens could not run here ({str(e)[:100]}), so the layout was not looked at."}
    return {"available": True, "findings": findings[:20], "note": ("The running app's first page was loaded at 320, 390, 768 and 1280px wide (signed-out view: pages behind a login were not looked at)." if live else "The page was loaded without its backend at 320, 390, 768 and 1280px wide; pages that need server data may look emptier here than live.")}


async def look(files: Dict[str, bytes]) -> Dict[str, Any]:
    """{"available": bool, "findings": [...]}. Findings name the platform, the page and the element."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"available": False, "findings": [], "note": "A browser for looking at the screens is not installed on this server, so the layout was not looked at."}
    uis = {p: json.loads(files[f"ui.{p}.json"].decode("utf-8", "replace")) for p in designs.PLATFORMS if f"ui.{p}.json" in files}
    uis = {p: designs.clean(d) for p, d in uis.items() if designs.clean(d)}
    if not uis and "index.html" in files:
        return await look_html(files)
    if not uis:
        return {"available": True, "findings": [], "note": "There are no screens to look at yet."}
    try:
        seed = json.loads(files.get("content.seed.json", b"{}").decode("utf-8", "replace"))
    except ValueError:
        seed = {}
    findings: List[str] = []
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=LAUNCH_ARGS)
            try:
                for platform, design in uis.items():
                  for (width, height) in SIZES[platform]:
                    ctxb = await browser.new_context(viewport={"width": width, "height": height})
                    page = await ctxb.new_page()
                    errors: List[str] = []
                    page.on("pageerror", lambda e: errors.append(str(e)[:120]))

                    async def route(r, _request=None):
                        if await _outside(r):
                            return
                        path = r.request.url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]
                        if path.endswith("/render.js") or path == "render.js":
                            return await r.fulfill(content_type="application/javascript; charset=utf-8", body=RENDER.read_text("utf-8"))
                        if path.startswith("__wb/content/"):
                            name = path[len("__wb/content/"):-5]
                            return await r.fulfill(json={"items": [{"id": f"s{i}", **x} for i, x in enumerate(seed.get(name, []) if isinstance(seed.get(name), list) else [])]})
                        if path in ("", "index.html"):
                            return await r.fulfill(content_type="text/html", body='<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>html,body{height:100%;margin:0}</style><div id="wb-app"></div>')
                        return await r.fulfill(status=404, body="")
                    await ctxb.route("**/*", route)
                    await page.goto("http://app.test/")
                    await page.add_script_tag(url="http://app.test/render.js")
                    for pg in design["pages"]:
                        await page.evaluate("([d, id, pf]) => WB.render(document.getElementById('wb-app'), d, id, {go: () => {}, platform: pf})", [design, pg["id"], platform])
                        await page.wait_for_timeout(300)
                        for f in await page.evaluate(PROBE):
                            line = f"{platform.capitalize()} {width}px, page “{pg['title']}”: {f}"
                            if line not in findings:
                                findings.append(line)
                    findings += [f"{platform.capitalize()}: a script error while drawing: {e}" for e in errors[:2] if e not in " ".join(findings)]
                    await ctxb.close()
            finally:
                await browser.close()
    except Exception as e:                                           # a browser that cannot start must not break the tool
        return {"available": False, "findings": [], "note": f"The browser for looking at the screens could not run here ({str(e)[:100]}), so the layout was not looked at."}
    return {"available": True, "findings": findings[:20], "note": "Drawn with the starter content at 320 and 390px wide (Android) and 900 and 1280px (Windows). The renderer wraps text and moves things down, so text never gets cut off."}


SHOT_SIZE = {"android": (390, 844), "windows": (1280, 720)}


async def _outside(r) -> bool:
    """A request to another site: pictures (https) are let through so photos show as a customer sees them; everything else is stopped. True = handled."""
    url = r.request.url
    if url.startswith("http://app.test/") or url.startswith("data:"):
        return False
    if url.startswith("https://") and r.request.resource_type == "image":
        await r.continue_()
    else:
        await r.abort()
    return True


async def shoot(files: Dict[str, bytes], limit: int = 4) -> Dict[str, Any]:
    """Screenshots (PNG bytes) of the app as a customer's device draws it: {"available", "shots": [(label, png)], "note"}. For a vision model; the measuring in `look` stays the proof."""
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"available": False, "shots": [], "note": "A browser for taking screenshots is not installed on this server."}
    uis = {p: designs.clean(json.loads(files[f"ui.{p}.json"].decode("utf-8", "replace"))) for p in designs.PLATFORMS if f"ui.{p}.json" in files}
    uis = {p: d for p, d in uis.items() if d}
    if not uis and "index.html" not in files:
        return {"available": True, "shots": [], "note": "There are no screens to take pictures of yet."}
    try:
        seed = json.loads(files.get("content.seed.json", b"{}").decode("utf-8", "replace"))
    except ValueError:
        seed = {}
    shots: List[Any] = []
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=LAUNCH_ARGS)
            try:
                jobs = [(p, SHOT_SIZE[p], d) for p, d in uis.items()] or [("android", SHOT_SIZE["android"], None), ("windows", SHOT_SIZE["windows"], None)]
                for platform, (w, h), design in jobs:
                    ctxb = await browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
                    page = await ctxb.new_page()

                    async def route(r, _request=None, _design=design):
                        if await _outside(r):
                            return
                        path = r.request.url.split("://", 1)[-1].split("/", 1)[-1].split("?")[0]
                        if _design is not None:
                            if path.endswith("render.js"):
                                return await r.fulfill(content_type="application/javascript; charset=utf-8", body=RENDER.read_text("utf-8"))
                            if path.startswith("__wb/content/"):
                                name = path[len("__wb/content/"):-5]
                                return await r.fulfill(json={"items": [{"id": f"s{i}", **x} for i, x in enumerate(seed.get(name, []) if isinstance(seed.get(name), list) else [])]})
                            if path in ("", "index.html"):
                                return await r.fulfill(content_type="text/html", body='<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>html,body{height:100%;margin:0}</style><div id="wb-app"></div>')
                            return await r.fulfill(status=404, body="")
                        body = files.get(path or "index.html")
                        if body is None:
                            return await r.fulfill(status=404, body="")
                        return await r.fulfill(content_type=(mimetypes.guess_type(path or "index.html")[0] or "text/plain") + "; charset=utf-8", body=body)
                    await ctxb.route("**/*", route)
                    await page.goto("http://app.test/")
                    if design is not None:
                        await page.add_script_tag(url="http://app.test/render.js")
                        for pg in design["pages"][:2]:
                            await page.evaluate("([d, id, pf]) => WB.render(document.getElementById('wb-app'), d, id, {go: () => {}, platform: pf})", [design, pg["id"], platform])
                            await page.wait_for_timeout(500)
                            shots.append((f"{platform.capitalize()} {w}px, page “{pg['title']}”", await page.screenshot()))
                    else:
                        await page.wait_for_timeout(600)
                        shots.append((f"Web app at {w}px wide", await page.screenshot()))
                    await ctxb.close()
            finally:
                await browser.close()
    except Exception as e:
        return {"available": False, "shots": [], "note": f"The browser for screenshots could not run here ({str(e)[:100]})."}
    return {"available": True, "shots": shots[:limit], "note": ""}
