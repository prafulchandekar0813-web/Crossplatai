"""The system report: one markdown file that says what the platform has been doing and why things failed, written for the person debugging it.

Different from the Reporter (core/reporter.py), which watches users for misuse. This reads the saved run traces (what the assistant tried, which tool calls failed and with what
exact arguments and error) and turns them into: a health summary, an automatic diagnosis, failures grouped by cause, and a timeline for every run that did not go cleanly.
Admin only. User messages appear only as short code spans, secrets in arguments are masked, and no API key is ever printed."""
import json
import re
import time
from collections import Counter, defaultdict
from typing import Any, Dict, List
from urllib.parse import urlparse

LIMIT_RUNS = 40
BENIGN = re.compile(r"does not count as a failure", re.I)
DIAGNOSES = [
    (re.compile(r"is generated from app\.model\.json", re.I), "The assistant tried to write or move files that app_edit generates (admin.json, content.seed.json, ui.*.json). Usually the app was started in a different folder from the hand-written code. Fix: always pass the same `path` to app_edit; `app_edit move_to` relocates an app."),
    (re.compile(r"loop detected", re.I), "The model repeated the same call without progress and was cut off. Often a symptom of an earlier failure it could not resolve, or of reading many files one by one (use read_file `paths`)."),
    (re.compile(r"Search provider returned HTTP", re.I), "The web search service was down or rejecting requests (not a platform bug). Check the search settings and key in Admin > Web search."),
    (re.compile(r"File not found", re.I), "A path was wrong (usually the wrong project folder). The error lists close matches."),
    (re.compile(r"already exists", re.I), "A name clashed (a list, page or element already exists). Check what a Manager design creates by itself (for example the private `orders` list) before the assistant adds the same name."),
    (re.compile(r"Blocked by the circuit breaker", re.I), "The circuit breaker stopped further tool calls after repeated failures. The breaker is a symptom: read the failures BEFORE it in the same run, that is the root cause."),
    (re.compile(r"Unknown tool", re.I), "The model called a tool that does not exist. A weaker model invents names; the prompt's model notes tell it to use only listed tools."),
    (re.compile(r"not valid JSON|invalid JSON|could not parse|cut off|max.tokens|must be of type", re.I), "Tool arguments were malformed or cut off. Raise `Longest reply (tokens)` in Admin > Model (8192+ is safer for whole-file writes)."),
    (re.compile(r"timed out", re.I), "A tool timed out. Check `tool_timeout_seconds` in Admin > Limits and whether the model server is slow."),
    (re.compile(r"wrong shape|must be a list|must be an object|failed, nothing was changed", re.I), "The platform rejected the shape of an edit. The message names the operation; compare with the example in the tool description."),
    (re.compile(r"not marked as a vision model", re.I), "The assistant asked for screenshots but vision is off (Admin > Model > vision)."),
]


def _code(text: Any, n: int = 240) -> str:
    return "`" + re.sub(r"\s+", " ", str(text or "")).strip()[:n].replace("`", "'") + "`"


def _shape(msg: str) -> str:
    """An error message with the particulars removed, so the same cause groups together."""
    m = re.sub(r"'[^']*'|\"[^\"]*\"|“[^”]*”", "'…'", str(msg))
    m = re.sub(r"\d+", "N", m)
    return re.sub(r"\s+", " ", m).strip()[:150]


def _diagnose(msg: str) -> str:
    return next((d for rx, d in DIAGNOSES if rx.search(msg)), "")


def _ts(t: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + " UTC"


async def _runs(db, since: float, run_id: str) -> List[Dict[str, Any]]:
    if run_id:
        rows = await db.fetchall("SELECT user_id, content FROM transient_logs WHERE log_type='run' AND ref=?", (run_id,))
    else:
        rows = await db.fetchall("SELECT user_id, content FROM transient_logs WHERE log_type='run' AND created_at>=? ORDER BY id DESC LIMIT 400", (since,))
    out = []
    for r in rows:
        try:
            t = json.loads(r["content"])
        except (ValueError, TypeError):
            continue
        if isinstance(t, dict):
            t["user_id"] = r["user_id"]
            out.append(t)
    return sorted(out, key=lambda t: t.get("started_at") or 0, reverse=True)


def _analyse(trace: Dict[str, Any]) -> Dict[str, Any]:
    ev = trace.get("events") or []
    tools: Dict[str, Dict[str, Any]] = {}
    fails, notes, order = [], [], []
    for e in ev:
        t = e.get("type")
        if t == "tool_start":
            tools[e.get("call_id")] = {"tool": e.get("tool"), "summary": e.get("summary"), "agent": e.get("agent"), "ts": e.get("ts")}
            order.append(e.get("call_id"))
        elif t == "tool_end":
            c = tools.setdefault(e.get("call_id"), {"tool": e.get("tool"), "agent": e.get("agent"), "ts": e.get("ts")})
            c.update(ok=bool(e.get("ok")) or bool(BENIGN.search(str(e.get("error") or e.get("summary") or ""))), ms=e.get("duration_ms"), result=e.get("summary"))
            if not e.get("ok") and not BENIGN.search(str(e.get("error") or e.get("summary") or "")):
                c["error"] = e.get("error") or e.get("summary") or ""
                c["args"] = e.get("args_full") or ""
                fails.append(c)
        elif t in ("diagnostic", "warning", "breaker", "checkpoint", "waiting", "context_compacted"):
            notes.append({"type": t, "text": e.get("message") or e.get("reason") or "", "ts": e.get("ts")})
    summary = trace.get("summary") or {}
    final = next((e.get("content") for e in reversed(ev) if e.get("type") == "final"), "")
    return {"tools": [tools[c] for c in order if c in tools], "fails": fails, "notes": notes, "summary": summary, "final": final}


def _settings_block(settings: Any) -> List[str]:
    eff = settings.effective
    host = urlparse(eff.openai.base_url).netloc or "(not set)"
    cb = eff.circuit_breaker
    return ["## Setup", f"- Model: `{eff.openai.model or '(not set)'}` at `{host}`; temperature {eff.openai.temperature}; max reply tokens {eff.openai.max_tokens}; vision {'on' if getattr(eff.openai, 'vision', False) else 'off'}; "
            f"tools fallback {'on' if eff.openai.retry_without_tools else 'off'}",
            f"- Limits: {cb.max_total_turns} rounds, {cb.max_tool_calls} tool calls, {cb.max_consecutive_failures} failures in a row stop an agent, {cb.max_checkpoints} checkpoints, finish gate {'on' if getattr(cb, 'finish_gate', False) else 'off'}",
            f"- Shell {'on' if eff.shell_enabled else 'off'}; Reporter {'on' if eff.reporter_enabled else 'off'}", ""]


async def build(db: Any, settings: Any, hours: int = 24, run_id: str = "", limit: int = LIMIT_RUNS) -> str:
    now = time.time()
    traces = await _runs(db, now - hours * 3600, run_id)
    lines = ["# System report", f"Generated {_ts(now)}. " + (f"Run `{run_id}`." if run_id else f"Last {hours} hour(s): {len(traces)} run(s)."), ""]
    lines += _settings_block(settings)
    if not traces:
        lines += ["## Nothing to report", "No saved runs in this period. Runs are kept for a limited time (see memory decay); ask for a longer period with `?hours=`.", ""]
        return "\n".join(lines)
    info = [(t, _analyse(t)) for t in traces]
    status = Counter(t.get("status") for t, _ in info)
    tool_ok, tool_bad = Counter(), Counter()
    causes: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"n": 0, "tool": "", "runs": set(), "example": ""})
    signals: Counter = Counter()
    for t, a in info:
        for c in a["tools"]:
            (tool_ok if c.get("ok", True) else tool_bad)[c.get("tool") or "?"] += 1
        for c in a["fails"]:
            k = (c.get("tool") or "?") + " | " + _shape(c.get("error") or "")
            row = causes[k]
            row["n"] += 1; row["tool"] = c.get("tool"); row["runs"].add(t.get("id")); row["example"] = row["example"] or c
        for n in a["notes"]:
            signals[n["type"] + (": " + _shape(n["text"])[:80] if n["type"] in ("diagnostic", "warning", "breaker") else "")] += 1
    lines += ["## Health", "| Result | Runs |", "|---|---|"] + [f"| {k} | {v} |" for k, v in status.most_common()]
    total_calls = sum(tool_ok.values()) + sum(tool_bad.values())
    lines += ["", f"Tool calls: {total_calls}, failed: {sum(tool_bad.values())}" + (f" ({100 * sum(tool_bad.values()) // max(total_calls, 1)}%)" if total_calls else "") + ".", ""]
    if tool_bad:
        lines += ["| Tool | OK | Failed |", "|---|---|---|"] + [f"| `{k}` | {tool_ok[k]} | {v} |" for k, v in tool_bad.most_common(8)] + [""]
    # diagnosis
    diag: List[str] = []
    grouped: Dict[str, Dict[str, Any]] = {}
    for k, v in sorted(causes.items(), key=lambda kv: -kv[1]["n"]):
        d = _diagnose(v["example"].get("error", "")) if v["example"] else ""
        if d:
            g = grouped.setdefault(d, {"n": 0, "tools": [], "runs": set()})
            g["n"] += v["n"]; g["runs"] |= v["runs"]
            if v["tool"] not in g["tools"]:
                g["tools"].append(v["tool"])
    for d, g in sorted(grouped.items(), key=lambda kv: -kv[1]["n"]):
        diag.append(f"- {g['n']}x in {len(g['runs'])} run(s) ({', '.join('`' + str(t) + '`' for t in g['tools'])}): {d}")
    for t, a in info:
        streak = 0
        for c in a["tools"]:
            streak = 0 if c.get("ok", True) else streak + 1
            if streak == 3 and c.get("tool") != "?":
                first = a["tools"][max(0, a["tools"].index(c) - 2)]
                diag.append(f"- Run `{t.get('id')}`: three failed calls in a row; root cause is the first one, `{first.get('tool')}`: {_code(first.get('error'), 160)}")
                break
        if t.get("status") in ("partial", "timeout", "error"):
            diag.append(f"- Run `{t.get('id')}` ended **{t.get('status')}**: " + (_code((a['summary'] or {}).get('reason') or next((n['text'] for n in a['notes'] if n['type'] == 'breaker'), '') or a['final'], 200)))
    if any("rejected tool calling" in k for k in signals):
        diag.append("- The model server rejected tool calling in some runs: the assistant could only chat. Use a model/endpoint that supports tools.")
    if any("finish reason: length" in k or "empty reply" in k for k in signals):
        diag.append("- The model returned empty or cut-off replies: raise the max reply tokens, or the model spent its allowance thinking.")
    lines += ["## Diagnosis", *(dict.fromkeys(diag) or ["Nothing wrong found automatically. If something still feels off, open the run timelines below."]), ""]
    if causes:
        lines += ["## Failures by cause", "| # | Tool | Cause (message with names and numbers removed) | Runs |", "|---|---|---|---|"]
        for i, (k, v) in enumerate(sorted(causes.items(), key=lambda kv: -kv[1]["n"])[:12], 1):
            lines.append(f"| {v['n']} | `{v['tool']}` | {_code(k.split(' | ', 1)[1], 150)} | {len(v['runs'])} |")
        lines += [""]
        lines += ["### Exact examples (one per cause)"]
        for k, v in sorted(causes.items(), key=lambda kv: -kv[1]["n"])[:6]:
            c = v["example"]
            lines += [f"**`{c.get('tool')}`**", f"- Error: {_code(c.get('error'), 700)}", f"- Arguments: {_code(c.get('args'), 900)}", ""]
    if signals:
        lines += ["## Platform signals", *[f"- {k} x{n}" for k, n in signals.most_common(10)], ""]
    lines += ["## Runs (newest first)"]
    shown = 0
    for t, a in info:
        clean = t.get("status") == "completed" and not a["fails"]
        head = f"`{t.get('id')}` {_ts(t.get('started_at') or 0)} user `{t.get('user_id')}` **{t.get('status')}**, {len(a['tools'])} tool call(s), {len(a['fails'])} failed, {int((a['summary'] or {}).get('duration_ms') or 0) // 1000}s"
        if clean or shown >= limit:
            lines.append(f"- {head}. Asked: {_code(t.get('prompt'), 100)}")
            continue
        shown += 1
        u = (a["summary"] or {}).get("usage") or {}
        lines += ["", f"### {head}", f"Asked: {_code(t.get('prompt'), 300)}", f"Model calls {u.get('llm_calls', '?')}, tokens {int(u.get('prompt_tokens') or 0) + int(u.get('completion_tokens') or 0)}.", "", "| # | Tool | Result |", "|---|---|---|"]
        for i, c in enumerate(a["tools"][:60], 1):
            res = ("ok" if c.get("ok", True) else "**FAILED** " + _code(c.get("error"), 160)) if "ok" in c else "no result"
            lines.append(f"| {i} | `{c.get('tool')}` | {res} |")
        if len(a["tools"]) > 60:
            lines.append(f"| … | {len(a['tools']) - 60} more | |")
        if a["notes"]:
            lines += ["", "Platform events: " + "; ".join(f"{n['type']}: {_code(n['text'], 120)}" for n in a["notes"][:8])]
        lines += ["", f"Final message: {_code(a['final'], 400)}"]
    lines += ["", "---", "How to use this: paste this file to the person fixing the platform. The Diagnosis section names likely causes; the Exact examples show the arguments the model sent and the platform's reply."]
    return "\n".join(lines) + "\n"
