"""Score how well the assistant builds apps, so a change to the system can be measured and not guessed.

Run on your server (the real model):
    python -m bench.run_bench --url https://your-app.onrender.com --admin-password '...' [--only cafe,salon] [--out bench_results]
Compare two runs:
    python -m bench.run_bench --compare bench_results/old.json bench_results/new.json

It signs in as a throw-away bench user, gives it the Master plan (needs the admin password), sends each brief as a normal chat message,
reads the event stream of the run, and scores it from what the assistant's own checks said. Nothing is written into other users' data.
"""
import argparse
import asyncio
import json
import os
import re
import sys
import time
import uuid
from typing import Any, Dict, List, Optional

import httpx

HERE = os.path.dirname(os.path.abspath(__file__))


def load_briefs(only: Optional[List[str]] = None) -> List[Dict[str, str]]:
    briefs = json.load(open(os.path.join(HERE, "briefs.json"), encoding="utf-8"))
    return [b for b in briefs if not only or b["id"] in only]


def parse_stream(text: str) -> List[Dict[str, Any]]:
    events = []
    for block in text.split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                try:
                    events.append(json.loads(line[6:]))
                except ValueError:
                    pass
    return events


def _num(pattern: str, text: str) -> Optional[float]:
    m = re.search(pattern, text or "", re.I)
    return float(m.group(1)) if m else None


def score_events(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Facts from one run's events, and a 0-100 score built from them. The weights are a judgement: they are written down here on purpose."""
    tools: Dict[str, int] = {}
    errors = repeated = 0
    last: Dict[str, Dict[str, Any]] = {}
    status, final_text, summary = "", "", {}
    breaker = checkpoints = compactions = 0
    for e in events:
        t = e.get("type")
        if t == "tool_start":
            tools[e.get("tool", "?")] = tools.get(e.get("tool", "?"), 0) + 1
        elif t == "tool_end":
            if not e.get("ok", True):
                errors += 1
            if "Same call as before" in str(e.get("summary", "")) or "Not run, to stop a loop" in str(e.get("preview", "")):
                repeated += 1
            last[e.get("tool", "?")] = e
        elif t == "breaker":
            breaker += 1
        elif t == "checkpoint":
            checkpoints += 1
        elif t == "context_compacted":
            compactions += 1
        elif t == "final":
            status, final_text = e.get("status", ""), e.get("content", "")
        elif t == "run_finished":
            summary = e
    calls = sum(tools.values())
    usage = summary.get("usage") or {}
    tokens = int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)

    def ok(tool: str) -> Optional[bool]:
        e = last.get(tool)
        return None if e is None else bool(e.get("ok", True)) and '"status": "error"' not in str(e.get("preview", ""))

    review = _num(r'"score"\s*:\s*([0-9.]+)', str((last.get("app_review") or {}).get("preview", "")))
    facts = {"status": status, "tool_calls": calls, "tool_errors": errors, "repeated_calls": repeated, "loop_stops": breaker, "checkpoints": checkpoints,
             "compactions": compactions, "files": len(summary.get("files") or []), "tokens": tokens, "seconds": round((summary.get("duration_ms") or 0) / 1000, 1),
             "check_build_ok": ok("check_build"), "data_check_ok": ok("app_data_check"), "looked_at_screens": "app_look" in tools or "app_see" in tools,
             "review_score": review, "final_chars": len(final_text)}
    pts = 0.0
    pts += 30 if status == "completed" else 12 if status == "partial" else 0                         # did it finish
    pts += 15 if facts["files"] else 0                                                               # did it write anything
    pts += 15 if facts["check_build_ok"] else 0                                                      # does the build check pass
    pts += 10 if facts["data_check_ok"] else 0                                                       # is the seeded data really shown
    pts += 5 if facts["looked_at_screens"] else 0                                                    # did it look at the screens
    pts += min(15.0, (review or 0) * 1.5)                                                            # the independent reviewer's score (0-10)
    pts -= min(10.0, errors * 1.0) + min(10.0, repeated * 2.0) + min(10.0, breaker * 5.0)            # waste: failed calls, repeats, loop stops
    facts["score"] = round(max(0.0, min(100.0, pts)), 1)
    return facts


async def run_brief(client: httpx.AsyncClient, brief: Dict[str, str], timeout: float = 1800) -> Dict[str, Any]:
    sid = "bench-" + brief["id"] + "-" + uuid.uuid4().hex[:6]
    t0 = time.monotonic()
    try:
        r = await client.post(f"/api/sessions/{sid}/chat", json={"prompt": brief["prompt"]}, timeout=timeout)
    except httpx.HTTPError as e:
        return {"id": brief["id"], "name": brief["name"], "error": f"no answer: {type(e).__name__}", "score": 0.0}
    if r.status_code != 200:
        return {"id": brief["id"], "name": brief["name"], "error": f"HTTP {r.status_code}: {r.text[:160]}", "score": 0.0}
    out = score_events(parse_stream(r.text))
    out.update(id=brief["id"], name=brief["name"], wall_seconds=round(time.monotonic() - t0, 1), session=sid)
    return out


async def run_all(client: httpx.AsyncClient, briefs: List[Dict[str, str]], progress=print) -> Dict[str, Any]:
    results = []
    for b in briefs:
        progress(f"building {b['id']} ...")
        res = await run_brief(client, b)
        progress(f"  {b['id']}: score {res.get('score')}  status {res.get('status') or res.get('error')}")
        results.append(res)
    n = len(results) or 1
    return {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "briefs": len(results), "average_score": round(sum(r.get("score", 0) for r in results) / n, 1),
            "tool_errors": sum(r.get("tool_errors", 0) for r in results), "repeated_calls": sum(r.get("repeated_calls", 0) for r in results),
            "loop_stops": sum(r.get("loop_stops", 0) for r in results), "tokens": sum(r.get("tokens", 0) for r in results), "results": results}


def table(report: Dict[str, Any]) -> str:
    rows = ["| brief | score | status | calls | errors | repeats | loop stops | build ok | data ok | review | tokens | seconds |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    mark = lambda v: "-" if v is None else ("yes" if v else "NO")
    for r in report["results"]:
        if r.get("error"):
            rows.append(f"| {r['id']} | 0 | {r['error']} |  |  |  |  |  |  |  |  |  |")
            continue
        rows.append(f"| {r['id']} | {r['score']} | {r['status']} | {r['tool_calls']} | {r['tool_errors']} | {r['repeated_calls']} | {r['loop_stops']} | {mark(r['check_build_ok'])} | "
                    f"{mark(r['data_check_ok'])} | {r['review_score'] if r['review_score'] is not None else '-'} | {r['tokens']} | {r['seconds']} |")
    rows.append(f"\nAverage score {report['average_score']} over {report['briefs']} briefs · tool errors {report['tool_errors']} · repeated calls {report['repeated_calls']} · "
                f"loop stops {report['loop_stops']} · tokens {report['tokens']}")
    return "\n".join(rows)


def compare(old: Dict[str, Any], new: Dict[str, Any]) -> str:
    o = {r["id"]: r for r in old["results"]}
    lines = [f"Average score: {old['average_score']} -> {new['average_score']} ({new['average_score'] - old['average_score']:+.1f})",
             f"Tool errors: {old['tool_errors']} -> {new['tool_errors']} · repeated calls: {old['repeated_calls']} -> {new['repeated_calls']} · loop stops: {old['loop_stops']} -> {new['loop_stops']} · tokens: {old['tokens']} -> {new['tokens']}", ""]
    for r in new["results"]:
        b = o.get(r["id"])
        if b is None:
            lines.append(f"{r['id']}: new brief, score {r.get('score')}")
            continue
        d = r.get("score", 0) - b.get("score", 0)
        lines.append(f"{r['id']}: {b.get('score')} -> {r.get('score')} ({d:+.1f}) {'better' if d > 3 else 'worse' if d < -3 else 'about the same'}")
    lines.append("\nWith ten briefs and one run each, a difference under about 5 points is noise: run it twice before believing a small change.")
    return "\n".join(lines)


async def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url"), ap.add_argument("--admin-password"), ap.add_argument("--only", default=""), ap.add_argument("--out", default="bench_results")
    ap.add_argument("--compare", nargs=2, metavar=("OLD", "NEW"))
    a = ap.parse_args(argv)
    if a.compare:
        print(compare(json.load(open(a.compare[0])), json.load(open(a.compare[1]))))
        return 0
    if not a.url or not a.admin_password:
        ap.error("--url and --admin-password are needed (the password only gives the bench user the Master plan)")
    user, pw = "bench_" + uuid.uuid4().hex[:6], "bench-" + uuid.uuid4().hex[:12]
    async with httpx.AsyncClient(base_url=a.url.rstrip("/"), timeout=60) as client, httpx.AsyncClient(base_url=a.url.rstrip("/"), timeout=60) as admin:
        r = await admin.post("/api/auth/login", json={"username": "admin", "password": a.admin_password})
        if r.status_code != 200:
            print("admin sign-in failed:", r.text[:120]); return 2
        r = await client.post("/api/auth/register", json={"username": user, "password": pw})
        if r.status_code != 200:
            print("could not create the bench user:", r.text[:120]); return 2
        g = await admin.post(f"/api/admin/users/{user}/plan", json={"plan": "master"})
        if g.status_code != 200:
            print("could not give the bench user the Master plan:", g.text[:120]); return 2
        report = await run_all(client, load_briefs([x for x in a.only.split(",") if x]))
    os.makedirs(a.out, exist_ok=True)
    path = os.path.join(a.out, time.strftime("bench-%Y%m%d-%H%M%S.json"))
    json.dump(report, open(path, "w"), indent=1)
    print("\n" + table(report) + f"\n\nSaved {path}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
