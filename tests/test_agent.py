"""End-to-end behaviour of the agent loop through the real HTTP API with a scripted model."""
import asyncio

import pytest


def types(events):
    return [e["type"] for e in events]


async def test_plain_chat_and_history_saved(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "hello there")
    final = next(e for e in events if e["type"] == "final")
    assert final["content"] == "Echo: hello there" and final["status"] == "completed"
    assert types(events)[0] == "run_started" and types(events)[-1] == "run_finished"
    msgs = (await c.get("/api/sessions/s1/messages")).json()["messages"]
    assert [(m["role"], m["status"]) for m in msgs] == [("user", "ok"), ("assistant", "ok")]
    assert msgs[1]["run_id"] == events[0]["run_id"]
    sessions = (await c.get("/api/sessions")).json()["sessions"]
    assert sessions[0]["id"] == "s1" and sessions[0]["title"] == "hello there"


async def test_circuit_breaker_resets_between_tasks(env):
    """Original bug: the breaker counted forever and every sub-agent died after ~15 requests."""
    c = await env.signup("alice")
    for i in range(25):
        events = await env.chat(c, "s1", f"message {i}")
        assert next(e for e in events if e["type"] == "final")["status"] == "completed", i


async def test_multi_agent_build_runs_workers_in_parallel_and_writes_files(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "Build a todo app")
    t = types(events)
    assert "plan" in t
    queued = [e for e in events if e["type"] == "agent_queued"]
    assert {e["role"] for e in queued} == {"Backend developer", "Frontend developer"}
    finished = {e["agent"]: e for e in events if e["type"] == "agent_finished"}
    assert set(finished) == {"orchestrator", "worker_1", "worker_2"}
    assert all(f["status"] == "completed" for f in finished.values())
    # both workers started before either finished (parallel)
    first_finish = min(i for i, e in enumerate(events) if e["type"] == "agent_finished" and e["agent"] != "orchestrator")
    # (queuing both is deterministic; the exact start order depends on scheduling, so it is not asserted)
    queued_at = [i for i, e in enumerate(events) if e["type"] == "agent_queued"]
    assert len(queued_at) == 2 and max(queued_at) < first_finish
    ws = (await c.get("/api/workspace")).json()["entries"]
    assert {"todo/backend/app.py", "todo/frontend/index.html"} <= {e["path"] for e in ws}
    done = events[-1]
    assert done["type"] == "run_finished" and sorted(done["files"]) == ["todo/backend/app.py", "todo/frontend/index.html"]
    assert done["usage"]["llm_calls"] >= 6 and done["usage"]["prompt_tokens"] > 0
    assert "todo api" in (await c.get("/api/workspace/file", params={"path": "todo/backend/app.py"})).json()["content"]
    # the stored trace can be replayed after the run
    run_id = events[0]["run_id"]
    stored = (await c.get(f"/api/runs/{run_id}")).json()["run"]
    assert any(e["type"] == "plan" for e in stored["events"])


async def test_loop_is_stopped_gracefully_with_a_summary(env):
    env.orch.settings.effective.circuit_breaker.max_loop_recoveries = 0          # the strict behaviour: the first loop stops the task
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "please loop forever")
    breaker = [e for e in events if e["type"] == "breaker"]
    assert breaker and "loop" in breaker[0]["reason"].lower()
    final = next(e for e in events if e["type"] == "final")
    assert final["status"] == "partial" and "stopped early" in final["content"].lower()
    # the model was asked to wrap up WITHOUT tools
    last = env.fake.state.calls[-1]
    assert "tools" not in last and last["messages"][-1]["content"].startswith("[System notice]")
    # and the breaker does not stay tripped for the next task
    again = await env.chat(c, "s1", "hello")
    assert next(e for e in again if e["type"] == "final")["status"] == "completed"


async def test_invalid_tool_json_is_reported_to_model_not_executed(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "badjson test")
    end = next(e for e in events if e["type"] == "tool_end")
    assert end["ok"] is False and "JSON" in end["summary"]
    assert next(e for e in events if e["type"] == "final")["content"] == "Recovered after the bad tool call."
    assert (await c.get("/api/workspace")).json()["entries"] == []  # nothing was written with default args


async def test_remember_tool_saves_fact_and_next_prompt_contains_it(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "please remember my name")
    assert any(e["type"] == "memory_saved" for e in events)
    facts = (await c.get("/api/memory")).json()["facts"]
    assert [f["fact"] for f in facts] == ["The user's name is Praful"] and facts[0]["category"] == "profile"
    await env.chat(c, "s2", "hello again")
    assert "The user's name is Praful" in env.fake.state.calls[-1]["messages"][0]["content"]
    # bob does not get alice's memory
    bob = await env.signup("bob")
    await env.chat(bob, "s1", "hello")
    assert "Praful" not in env.fake.state.calls[-1]["messages"][0]["content"]
    # user can delete memories
    assert (await c.delete(f"/api/memory/{facts[0]['id']}")).status_code == 200
    assert (await c.get("/api/memory")).json()["facts"] == []


async def test_llm_failure_is_an_honest_error_and_not_sent_back_to_model(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "fail now")
    final = next(e for e in events if e["type"] == "final")
    assert final["status"] == "error" and "boom" in final["content"] and "Task completed" not in final["content"]
    msgs = (await c.get("/api/sessions/s1/messages")).json()["messages"]
    assert msgs[-1]["status"] == "error"
    await env.chat(c, "s1", "hello")
    sent = env.fake.state.calls[-1]["messages"]
    assert not any("boom" in str(m.get("content")) for m in sent)  # errors never poison the model's context
    # consecutive user messages (the failed turn had no reply) are merged for strict chat templates
    roles = [m["role"] for m in sent if m["role"] != "system"]
    assert all(a != b for a, b in zip(roles, roles[1:]))


async def test_model_without_tool_support_degrades_with_a_warning(env):
    env.fake.state.reject_tools = True
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "hello")
    assert any(e["type"] == "warning" and "tool" in e["message"].lower() for e in events)
    assert next(e for e in events if e["type"] == "final")["content"] == "Echo: hello"


async def test_stop_button_cancels_a_running_task(env):
    c = await env.signup("alice")
    task = asyncio.create_task(c.post("/api/sessions/s1/chat", json={"prompt": "slow please"}))
    for _ in range(100):
        await asyncio.sleep(0.02)
        active = env.orch.runs.active_for("alice")
        if active:
            break
    assert active
    assert (await c.post(f"/api/runs/{active.id}/cancel")).json() == {"cancelled": True}
    resp = await task
    from tests.conftest import parse_sse
    events = parse_sse(resp.text)
    assert next(e for e in events if e["type"] == "final")["status"] == "cancelled"
    assert env.orch.runs.active_for("alice") is None
    again = await env.chat(c, "s1", "hello")  # can run again immediately
    assert next(e for e in again if e["type"] == "final")["status"] == "completed"


async def _start_slow(env, c, sid):
    task = asyncio.create_task(c.post(f"/api/sessions/{sid}/chat", json={"prompt": "slow please"}))
    for _ in range(150):
        await asyncio.sleep(0.02)
        if env.orch.runs.active_for("alice", sid):
            return task
    raise AssertionError(f"the task in {sid} did not start")


async def _stop_all(env, tasks):
    for r in env.orch.runs.active_list("alice"):
        r.task.cancel()
    for t in tasks:
        await t


async def test_one_task_per_chat_and_three_chats_at_once(env):
    c = await env.signup("alice")
    tasks = [await _start_slow(env, c, f"s{i}") for i in (1, 2, 3)]
    assert len(env.orch.runs.active_list("alice")) == 3                       # three chats work at the same time
    same = await c.post("/api/sessions/s1/chat", json={"prompt": "hi"})
    assert same.status_code == 409 and "This chat already" in same.json()["error"]
    fourth = await c.post("/api/sessions/s4/chat", json={"prompt": "hi"})
    assert fourth.status_code == 409 and "limit is 3" in fourth.json()["error"]
    sessions = (await c.get("/api/sessions")).json()
    assert {r["session_id"] for r in sessions["active_runs"]} == {"s1", "s2", "s3"} and sessions["max_runs"] == 3
    assert (await c.get("/api/sessions/s2/messages")).json()["active_run"] == env.orch.runs.active_for("alice", "s2").id
    assert (await c.get("/api/sessions/s4/messages")).json()["active_run"] is None
    assert (await c.delete("/api/sessions/s3")).status_code == 409           # a working chat cannot be deleted
    await _stop_all(env, tasks)


async def test_the_limit_per_user_is_set_by_the_administrator(env):
    c = await env.signup("alice")
    env.orch.settings.effective.max_runs_per_user = 1
    task = await _start_slow(env, c, "s1")
    r = await c.post("/api/sessions/s2/chat", json={"prompt": "hi"})
    assert r.status_code == 409 and "limit is 1" in r.json()["error"]
    await _stop_all(env, [task])
    ok = await env.chat(c, "s2", "hello")                                     # free again once the first one is stopped
    assert next(e for e in ok if e["type"] == "final")["status"] == "completed"


async def test_other_users_are_not_counted_against_you(env):
    a, b = await env.signup("alice"), await env.signup("bob")
    ta = await _start_slow(env, a, "s1")
    ok = await env.chat(b, "s1", "hello")
    assert next(e for e in ok if e["type"] == "final")["status"] == "completed"
    await _stop_all(env, [ta])


async def test_knowledge_base_flow(env):
    admin = await env.new_client()
    await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
    doc = b"# Memory decay\n\nTransient run traces expire after a TTL while long-term facts are kept forever.\n"
    r = await admin.put("/api/knowledge/decay.md", content=doc)
    assert r.status_code == 200 and r.json()["converter"] == "text"
    assert [d["filename"] for d in (await admin.get("/api/knowledge")).json()["documents"]] == ["decay.md"]
    user = await env.signup("alice")
    # users never see what admins added, but the assistant can still use it (with the name hidden)
    assert (await user.get("/api/knowledge")).json()["documents"] == []
    found = (await user.get("/api/knowledge/search", params={"q": "how do traces expire"})).json()["matches"]
    assert found and found[0]["filename"] == "Shared knowledge"
    events = await env.chat(user, "s1", "kb question")
    end = next(e for e in events if e["type"] == "tool_end")
    assert end["ok"] and "matching passage" in end["summary"]
    assert (await admin.delete("/api/knowledge/decay.md")).status_code == 200
    assert (await user.get("/api/knowledge/search", params={"q": "traces expire"})).json()["matches"] == []


async def test_user_knowledge_is_private_and_limited(env):
    alice, bob = await env.signup("alice"), await env.signup("bob")
    assert (await alice.put("/api/knowledge/mine.md", content=b"# Secret\n\nThe launch code is pineapple.")).status_code == 200
    info = (await alice.get("/api/knowledge")).json()
    assert [d["filename"] for d in info["documents"]] == ["mine.md"] and info["quota_bytes"] and info["usage_bytes"] > 0
    assert (await bob.get("/api/knowledge")).json()["documents"] == []
    assert (await bob.get("/api/knowledge/search", params={"q": "launch code pineapple"})).json()["matches"] == []
    assert (await alice.get("/api/knowledge/search", params={"q": "launch code pineapple"})).json()["matches"]
    assert (await bob.delete("/api/knowledge/mine.md")).status_code == 404
    # quota: 1 MB limit, second 700 KB file does not fit
    env.orch.settings.effective.kb_quota_mb = 1
    big = b"# Big\n\n" + b"word " * 140000
    assert (await alice.put("/api/knowledge/big1.md", content=big)).status_code == 200
    r = await alice.put("/api/knowledge/big2.md", content=big)
    assert r.status_code == 422 and "full" in r.json()["error"]
    assert (await alice.delete("/api/knowledge/big1.md")).status_code == 200


async def test_events_can_be_replayed_after_disconnect(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "hello")
    run_id = events[0]["run_id"]
    from tests.conftest import parse_sse
    replay = parse_sse((await c.get(f"/api/runs/{run_id}/events", params={"after": events[2]["seq"]})).text)
    assert [e["seq"] for e in replay] == [e["seq"] for e in events[3:]]


async def test_validation_limits(env):
    c = await env.signup("alice")
    assert (await c.post("/api/sessions/s1/chat", json={"prompt": "   "})).status_code == 400
    assert (await c.post("/api/sessions/s1/chat", json={"prompt": "x" * 9000})).status_code == 413
    assert (await c.post("/api/sessions/bad id!/chat", json={"prompt": "hi"})).status_code in (400, 404)
    assert (await c.post("/api/sessions/s1/chat", json={})).status_code == 422


async def test_unconfigured_model_gives_clear_message(env):
    env.settings.update({"openai": {"base_url": "", "model": ""}})
    c = await env.signup("alice")
    r = await c.post("/api/sessions/s1/chat", json={"prompt": "hi"})
    assert r.status_code == 503 and "Admin" in r.json()["error"]


async def test_delete_session_and_user_wipe(env):
    c = await env.signup("alice")
    await env.chat(c, "s1", "Build a todo app")
    assert (await c.delete("/api/sessions/s1")).status_code == 200
    assert (await c.get("/api/sessions")).json()["sessions"] == []
    admin = await env.new_client()
    await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
    assert (await admin.delete("/api/admin/users/alice")).status_code == 200
    assert not (env.orch.workspace_root / "alice").exists()
    assert (await c.get("/api/sessions")).status_code == 401


async def test_a_quiet_model_is_asked_again_and_the_user_never_sees_admin_advice(env):
    c = await env.signup("alice")
    events = await env.chat(c, "q1", "be silent please")
    final = next(e for e in events if e["type"] == "final")
    assert final["content"] == "Here is the answer after a pause." and final["status"] == "completed"
    assert any(e["type"] == "diagnostic" and "empty reply" in e["message"] for e in events)           # recorded for the administrator

    events = await env.chat(c, "q2", "mute")
    text = next(e for e in events if e["type"] == "final")["content"]
    assert "Admin" not in text and "Model" not in text and "Try rephrasing" not in text and "send your message again" in text


async def test_a_task_that_is_making_progress_carries_on_past_the_round_limit_with_checkpoints(env):
    env.orch.settings.effective.circuit_breaker.max_total_turns = 3
    env.orch.settings.effective.circuit_breaker.finish_gate = False
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "run the marathon")
    checkpoints = [e for e in events if e["type"] == "checkpoint"]
    final = next(e for e in events if e["type"] == "final")
    assert len(checkpoints) == 2 and final["status"] == "completed" and "seven parts" in final["content"]
    assert not [e for e in events if e["type"] == "breaker"]


async def test_checkpoints_can_be_turned_off_and_then_the_first_limit_stops_the_task(env):
    env.orch.settings.effective.circuit_breaker.max_total_turns = 3
    env.orch.settings.effective.circuit_breaker.max_checkpoints = 0
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "run the marathon")
    assert [e for e in events if e["type"] == "breaker"] and next(e for e in events if e["type"] == "final")["status"] == "partial"


async def test_the_token_budget_ends_a_long_task_with_a_summary(env):
    env.orch.settings.effective.circuit_breaker.max_total_turns = 3
    env.orch.settings.effective.circuit_breaker.max_task_tokens = 1
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "run the marathon")
    b = [e for e in events if e["type"] == "breaker"]
    assert b and "token budget" in b[0]["reason"] and next(e for e in events if e["type"] == "final")["status"] == "partial"


async def test_big_ui_is_held_back_once_until_the_design_guide_is_loaded(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "please write the uipage now")
    tools = [(e.get("tool"), e["type"]) for e in events if e["type"] in ("tool_start",)]
    names = [t for t, _ in tools]
    assert names[:3] == ["write_file", "use_skill", "write_file"]
    ends = [e for e in events if e["type"] == "tool_end"]
    assert ends[0]["ok"] is False and "use_skill" in str(ends[0].get("preview", "")) + str(ends[0].get("summary", ""))
    assert ends[2]["ok"] is True and next(e for e in events if e["type"] == "final")["status"] == "completed"
    assert not [e for e in events if e["type"] == "breaker"]


async def test_links_in_the_users_message_are_opened_before_the_model_answers(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "What does https://example.invalid/docs say about setup?")
    started = [e for e in events if e["type"] == "tool_start" and e["tool"] == "read_url"]
    assert started and started[0]["args"]["url"] == "https://example.invalid/docs"
    assert next(e for e in events if e["type"] == "final")["status"] == "completed"


async def test_read_url_falls_back_to_the_page_scraper_when_the_plain_reader_fails():
    from types import SimpleNamespace
    from llm_agent.tools import registry

    class Fetch:
        async def read(self, url, offset=0, links=False):
            return {"status": "error", "error": "No readable text (JavaScript)"}

    class Scraper:
        enabled = True

        async def scrape(self, user, url, offset=0, wait_ms=0):
            return {"status": "success", "content": "# Page", "total_chars": 6}

    rc = SimpleNamespace(scrapes=0)
    ctx = SimpleNamespace(fetch=Fetch(), scrape=Scraper(), rc=rc, cfg=SimpleNamespace(scrape_task_limit=2), user_id="u")
    res = await registry._read_url(ctx, {"url": "https://x.test/app"})
    assert res["status"] == "success" and "page scraper" in res["note"] and rc.scrapes == 1
    rc.scrapes = 2                                                       # the per-task allowance is used up: the plain error is returned as it was
    assert (await registry._read_url(ctx, {"url": "https://x.test/app"}))["status"] == "error"


async def test_the_finish_gate_sends_the_assistant_back_to_check_unchecked_changes(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "run the marathon")
    gates = [e for e in events if e["type"] == "diagnostic" and "Finish gate" in e["message"]]
    final = next(e for e in events if e["type"] == "final")
    assert len(gates) == 2 and final["status"] == "completed" and "seven parts" in final["content"]          # twice at most, then it answers


def test_the_working_method_and_model_notes_are_always_in_the_prompt():
    from llm_agent.config import SystemConfig
    from llm_agent.core import prompts
    cfg = SystemConfig()
    cfg.system_prompt = "You are a custom prompt."
    cfg.openai.model = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    text = prompts.build_system_prompt(cfg, "orchestrator", "", "u", False, [], [])
    assert "How you work" in text and "VERIFY BEFORE YOU CLAIM" in text and "Model notes" in text and "You are a custom prompt." in text
    cfg.openai.model = "gpt-x"
    assert "Model notes" not in prompts.build_system_prompt(cfg, "orchestrator", "", "u", False, [], [])
    assert "How you work" not in prompts.build_system_prompt(cfg, "worker", "dev", "u", False, [], [])


async def test_screenshots_go_to_a_vision_model_only(tmp_path):
    from types import SimpleNamespace
    from llm_agent import app_look
    from llm_agent.tools import app_edit
    from llm_agent.tools.file_manager import WorkspaceFiles
    (tmp_path / "index.html").write_text('<!doctype html><meta name="viewport" content="width=device-width"><h1>Hi</h1>')
    rc = SimpleNamespace(pending_images=[])
    ctx = SimpleNamespace(cfg=SimpleNamespace(openai=SimpleNamespace(vision=False)), files=WorkspaceFiles(tmp_path), rc=rc)
    off = await app_edit._app_see(ctx, {})
    assert off["status"] == "error" and "not marked as a vision model" in off["error"] and not rc.pending_images
    ctx.cfg.openai.vision = True
    shots = await app_look.shoot({"index.html": (tmp_path / "index.html").read_bytes()})
    if not shots["available"]:
        return                                                                       # no Chromium on this machine: nothing is claimed
    on = await app_edit._app_see(ctx, {})
    assert on["status"] == "success" and rc.pending_images and rc.pending_images[0][1][:4] == b"\x89PNG"


async def test_the_system_report_explains_failures_and_is_admin_only(env):
    c = await env.signup("alice")
    await env.chat(c, "s1", "please write the uipage now")                      # the first write is held back: the held-back write is a harmless nudge, not counted as a failure
    admin = await env.new_client()
    await admin.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"})
    r = await admin.get("/api/admin/system-report?hours=1")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/markdown")
    text = r.text
    assert "# System report" in text and "## Diagnosis" in text and "Tool calls: 3, failed: 0" in text and "Finish gate" in text
    assert "Model:" in text and "api_key" not in text.lower().replace("api_key=", "") and "sk-" not in text
    assert (env.orch.data_dir / "system_report.md").exists()                    # also kept on disk after a problem run
    assert (await c.get("/api/admin/system-report")).status_code in (401, 403)
    one = await admin.get("/api/admin/system-report?run=zzzz")
    assert "Nothing to report" in one.text


def test_the_system_report_diagnoses_the_causes_seen_in_a_real_report():
    from llm_agent.core import sysreport
    gen = "'admin.json' is generated from app.model.json and is overwritten by it. Change the app with app_edit"
    assert "same `path`" in sysreport._diagnose(gen) and "malformed" not in sysreport._diagnose(gen)      # it used to blame 'JSON' in the file name
    assert "repeated the same call" in sysreport._diagnose("Skipped: Kept repeating the same 'read_file' call without making progress (loop detected).")
    assert "search service" in sysreport._diagnose("Search provider returned HTTP 503. Do not keep searching now")
    assert "Not written yet (this does not count as a failure)." and sysreport.BENIGN.search("Not written yet (this does not count as a failure).")
    assert sysreport._shape("'a.json' x 12 “y”") == "'…' x N '…'"


def test_double_encoded_arguments_are_repaired_and_unusual_op_shapes_accepted():
    from llm_agent import app_model
    from llm_agent.tools import registry
    spec = registry.build_registry()["app_edit"]
    args = {"path": "p", "ops": '[{"set_app": {"name": "P", "platforms": ["android"]}}]'}      # an array sent as text, the commonest failure in real runs
    assert registry.validate_args(spec, args) is None and isinstance(args["ops"], list)
    one = {"ops": {"op": "set_app", "name": "P"}}
    assert registry.validate_args(spec, one) is None and one["ops"] == [{"op": "set_app", "name": "P"}]
    assert registry.validate_args(spec, {"ops": "not json"}) == "Argument 'ops' must be of type array"
    m, _ = app_model.apply(app_model.new(), [{"set_app": {"name": "P", "platforms": ["android"]}}, {"type": "add_collection", "name": "c", "fields": ["name"]}, {"op": "addItems", "collection": "c", "items": [{"name": "a"}]}])
    assert m["collections"][0]["items"] == [{"name": "a"}]


async def test_an_identical_failed_call_is_not_sent_again_until_something_changes(env):
    from llm_agent.core.agent import _sig
    from types import SimpleNamespace
    a, b = SimpleNamespace(name="patch_file", args={"path": "x", "edits": [1]}), SimpleNamespace(name="patch_file", args={"edits": [1], "path": "x"})
    assert _sig(a) == _sig(b)                                                   # same arguments in any key order are the same call


def test_llm_extra_parameters_and_trusted_sources_are_validated_and_used():
    from llm_agent import config
    from llm_agent.config import SystemConfig
    from llm_agent.core import prompts
    cfg = SystemConfig()
    assert cfg.circuit_breaker.max_checkpoints >= 12 and cfg.problems() == []
    cfg.openai.extra_params = '{"top_p": 0.9, "chat_template_kwargs": {"enable_thinking": false}, "model": "evil"}'
    assert any("may not set model" in p for p in cfg.problems())
    assert config.extra_params(cfg.openai.extra_params) == {"top_p": 0.9, "chat_template_kwargs": {"enable_thinking": False}}      # the platform's own keys can never be overridden
    cfg.openai.extra_params = "{nope"
    assert any("JSON object" in p for p in cfg.problems())
    cfg.openai.extra_params = ""
    cfg.trusted_sources = "Flask | https://flask.palletsprojects.com/ | web apps\nnot a link"
    assert any("web address" in p for p in cfg.problems())
    cfg.trusted_sources = "Flask | https://flask.palletsprojects.com/ | web apps"
    text = prompts.build_system_prompt(cfg, "orchestrator", "", "u", False, [], [])
    assert "Trusted sources (approved" in text and "https://flask.palletsprojects.com/" in text and "Web search is off" in text


async def test_a_message_can_be_edited_by_rewinding_the_chat_to_it(env):
    c = await env.signup("alice")
    await env.chat(c, "s1", "first question")
    await env.chat(c, "s1", "second question")
    msgs = (await c.get("/api/sessions/s1/messages")).json()["messages"]
    second = next(m for m in msgs if m["role"] == "user" and m["content"] == "second question")
    r = await c.post("/api/sessions/s1/rewind", json={"message_id": second["id"]})
    assert r.status_code == 200 and r.json()["text"] == "second question"
    left = (await c.get("/api/sessions/s1/messages")).json()["messages"]
    assert [m["content"] for m in left if m["role"] == "user"] == ["first question"] and all(m["id"] < second["id"] for m in left)     # that message and its answer are gone
    assert (await c.post("/api/sessions/s1/rewind", json={"message_id": 999999})).status_code == 404
    other = await env.signup("bob")
    assert (await other.post("/api/sessions/s1/rewind", json={"message_id": left[0]["id"]})).status_code == 404       # nobody else's chat
    assert (await c.post("/api/sessions/s1/rewind", json={})).json()["text"] == "first question"                       # no id: the last message


def test_the_cooldown_error_says_how_long_to_wait():
    from llm_agent.plans import PlanError
    e = PlanError("wait", 429, 1234)
    assert e.retry_after == 1234 and PlanError("x").retry_after == 0


async def test_two_chats_of_one_user_edit_the_same_app_one_after_the_other(monkeypatch):
    from types import SimpleNamespace
    from llm_agent.tools import app_edit
    live, worst, order = 0, 0, []

    async def fake(ctx, a):
        nonlocal live, worst
        live += 1
        worst = max(worst, live)
        await asyncio.sleep(0.03)
        order.append(a["n"])
        live -= 1
        return {"ok": True}
    monkeypatch.setattr(app_edit, "_app_edit_locked", fake)
    me, other = SimpleNamespace(user_id="alice"), SimpleNamespace(user_id="bob")
    await asyncio.gather(app_edit._app_edit(me, {"path": "shop", "n": 1}), app_edit._app_edit(me, {"path": "shop", "n": 2}), app_edit._app_edit(me, {"path": "shop/", "n": 3}))
    assert worst == 1 and order == [1, 2, 3]                                   # same user and app: strictly one at a time
    worst = 0
    await asyncio.gather(app_edit._app_edit(me, {"path": "shop", "n": 4}), app_edit._app_edit(me, {"path": "blog", "n": 5}), app_edit._app_edit(other, {"path": "shop", "n": 6}))
    assert worst == 3                                                          # other apps and other users are not held up


async def test_a_model_that_rereads_a_long_file_is_moved_on_to_the_next_part(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "stuckread please")
    assert not [e for e in events if e["type"] == "breaker"]                       # the task was not stopped
    final = next(e for e in events if e["type"] == "final")
    assert final["status"] == "completed" and "done" in final["content"].lower()
    reads = [e for e in events if e["type"] == "tool_start" and e["tool"] == "read_file"]
    assert len(reads) >= 5
    sent = " ".join(str(m.get("content", "")) for m in env.fake.state.calls[-1]["messages"] if m["role"] == "tool")
    assert "NEXT part" in sent                                                      # the system continued the file for the model


async def test_a_repeated_failing_patch_gets_a_clear_instruction_not_a_stop(env):
    c = await env.signup("alice")
    events = await env.chat(c, "s1", "stuckpatch please")
    assert not [e for e in events if e["type"] == "breaker"]
    final = next(e for e in events if e["type"] == "final")
    assert final["status"] == "completed" and "edit_lines" in final["content"]


async def test_trying_again_after_a_loop_stop_starts_with_the_way_out(env):
    env.orch.settings.effective.circuit_breaker.max_loop_recoveries = 0
    c = await env.signup("alice")
    stopped = await env.chat(c, "s1", "please loop forever")
    assert "loop detected" in next(e for e in stopped if e["type"] == "final")["content"]
    await env.chat(c, "s1", "try again")
    sent = str(env.fake.state.calls[-1]["messages"][-1]["content"])
    assert "try again" in sent and "previous attempt in this chat stopped" in sent and "offset" in sent
    await env.chat(c, "s1", "thanks, now something else")                         # a later, normal message is not tagged again
    assert "previous attempt in this chat stopped" not in str(env.fake.state.calls[-1]["messages"][-1]["content"])


def test_model_is_told_once_when_most_of_the_token_budget_is_used():
    from types import SimpleNamespace
    from llm_agent.core.agent import Agent as AgentLoop
    fake = SimpleNamespace(rc=SimpleNamespace(cfg=SimpleNamespace(circuit_breaker=SimpleNamespace(max_task_tokens=1000)), usage={"prompt_tokens": 700, "completion_tokens": 50}),
                           BUDGET_WARN=AgentLoop.BUDGET_WARN)
    msgs = []
    AgentLoop._budget_nudge(fake, msgs)
    assert msgs == []                                                       # 75%: nothing yet
    fake.rc.usage["prompt_tokens"] = 800
    AgentLoop._budget_nudge(fake, msgs)
    AgentLoop._budget_nudge(fake, msgs)
    assert len(msgs) == 1 and "85%" in msgs[0]["content"] and "final answer" in msgs[0]["content"]      # once, and it says what to do
    fake2 = SimpleNamespace(rc=SimpleNamespace(cfg=SimpleNamespace(circuit_breaker=SimpleNamespace(max_task_tokens=1000)), usage={"prompt_tokens": 930, "completion_tokens": 0}), BUDGET_STOP=AgentLoop.BUDGET_STOP)
    assert "930 of 1,000" in AgentLoop._over_budget(fake2)
    fake2.rc.usage["prompt_tokens"] = 900
    assert AgentLoop._over_budget(fake2) is None
