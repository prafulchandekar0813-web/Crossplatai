"""The scoring tool (bench/run_bench.py). With the fake model these tests prove the tool works, not how good any model is."""
import json

from bench import run_bench as rb


def test_ten_briefs_each_with_a_prompt():
    briefs = rb.load_briefs()
    assert len(briefs) == 10 and len({b["id"] for b in briefs}) == 10 and all(len(b["prompt"]) > 40 for b in briefs)
    assert [b["id"] for b in rb.load_briefs(["cafe"])] == ["cafe"]


def events(**kw):
    ev = [{"type": "tool_start", "tool": "write_file"}, {"type": "tool_end", "tool": "write_file", "ok": True, "summary": "", "preview": ""},
          {"type": "tool_start", "tool": "check_build"}, {"type": "tool_end", "tool": "check_build", "ok": True, "summary": "", "preview": '{"status": "ok"}'},
          {"type": "tool_start", "tool": "app_data_check"}, {"type": "tool_end", "tool": "app_data_check", "ok": True, "summary": "", "preview": '{"status": "ok"}'},
          {"type": "tool_start", "tool": "app_look"}, {"type": "tool_end", "tool": "app_look", "ok": True, "summary": "", "preview": ""},
          {"type": "tool_start", "tool": "app_review"}, {"type": "tool_end", "tool": "app_review", "ok": True, "summary": "", "preview": '{"score": 8}'}]
    return ev + [{"type": "final", "status": kw.get("status", "completed"), "content": "done"},
                 {"type": "run_finished", "files": ["app.py", "static/index.html"], "duration_ms": 90000, "usage": {"prompt_tokens": 9000, "completion_tokens": 1000}}]


def test_a_clean_build_scores_high_and_a_wasteful_one_scores_lower():
    clean = rb.score_events(events())
    assert clean["score"] >= 85 and clean["check_build_ok"] and clean["data_check_ok"] and clean["review_score"] == 8 and clean["tokens"] == 10000 and clean["seconds"] == 90.0
    messy = events()
    messy[1:1] = [{"type": "tool_end", "tool": "patch_file", "ok": False}, {"type": "tool_end", "tool": "read_file", "ok": True, "summary": "Same call as before: reused the earlier result"},
                  {"type": "breaker", "reason": "loop"}]
    m = rb.score_events(messy)
    assert m["tool_errors"] == 1 and m["repeated_calls"] == 1 and m["loop_stops"] == 1 and m["score"] < clean["score"] - 5


def test_a_failed_check_and_a_stopped_run_are_visible_in_the_score():
    ev = events(status="partial")
    ev[3] = {"type": "tool_end", "tool": "check_build", "ok": True, "summary": "", "preview": '{"status": "error"}'}
    r = rb.score_events(ev)
    assert r["check_build_ok"] is False and r["status"] == "partial" and r["score"] < 80
    assert rb.score_events([])["score"] == 0.0


def test_report_table_and_comparison():
    good = {"when": "t", "briefs": 1, "average_score": 90.0, "tool_errors": 0, "repeated_calls": 0, "loop_stops": 0, "tokens": 10,
            "results": [{"id": "cafe", "name": "Café", **rb.score_events(events())}]}
    bad = {**good, "average_score": 60.0, "results": [{"id": "cafe", "name": "Café", "score": 60.0, **{k: v for k, v in rb.score_events(events()).items() if k != "score"}}]}
    assert "| cafe |" in rb.table(good) and "Average score 90.0" in rb.table(good)
    text = rb.compare(good, bad)
    assert "90.0 -> 60.0" in text and "worse" in text and "noise" in text


async def test_it_runs_end_to_end_against_the_server(env):
    c = await env.signup("benchuser")
    report = await rb.run_all(c, rb.load_briefs(["cafe", "salon"]), progress=lambda *_: None)
    assert report["briefs"] == 2 and len(report["results"]) == 2
    for r in report["results"]:
        assert r["status"] == "completed" and r["session"].startswith("bench-") and "error" not in r
    json.dumps(report)                                             # it must be savable as it is
