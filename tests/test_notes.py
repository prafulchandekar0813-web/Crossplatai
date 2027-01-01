"""Notes: the conversation written up as useful, private, searchable notes."""
import pytest

from llm_agent.notes import NoteError, parse


async def test_notes_update_instead_of_duplicating_and_search_by_words(env):
    n = env.orch.notes
    a = await n.add("u1", "Salon app plan", "Booking app with services and a calendar.")
    b = await n.add("u1", "Salon app plan", "Now with prices added.")
    assert a["id"] == b["id"] and b["updated"] and len(await n.list("u1")) == 1
    await n.add("u1", "Shipping rules", "Free delivery above 500 rupees.")
    assert (await n.search("u1", "delivery rupees"))[0]["title"] == "Shipping rules"
    assert await n.search("u1", "zebra") == [] and len(await n.search("u1", "")) == 2
    assert await n.search("u2", "salon") == []                                   # never another user's notes
    with pytest.raises(NoteError):
        await n.add("u1", "x", "short")


def test_the_model_reply_is_parsed_defensively():
    assert parse('Sure! {"notes":[{"title":"A","body":"Body text"},{"title":"","body":"x"},"junk"]} done') == [{"title": "A", "body": "Body text"}]
    assert parse("no json") == [] and parse('{"notes": 5}') == []


async def test_a_chat_can_be_written_up_as_notes_and_the_notes_are_private(env):
    c = await env.signup("ann")
    other = await env.signup("bob")
    await c.post("/api/sessions/s1/chat", json={"prompt": "Let's plan a salon booking app with a calendar"})
    r = await c.post("/api/notes/from-chat", json={"session_id": "s1"})
    assert r.status_code == 200 and r.json()["notes"][0]["title"] == "Salon app plan"
    notes = (await c.get("/api/notes")).json()["notes"]
    assert notes[0]["source"] == "chat" and "calendar" in notes[0]["body"]
    assert (await other.get("/api/notes")).json()["notes"] == []
    assert (await other.post("/api/notes/from-chat", json={"session_id": "s1"})).status_code == 404
    assert (await other.delete(f"/api/notes/{notes[0]['id']}")).status_code == 404
    assert (await c.delete(f"/api/notes/{notes[0]['id']}")).status_code == 200


async def test_unusable_model_reply_and_empty_chats_give_a_clear_error(env):
    c = await env.signup("ann")
    await c.post("/api/sessions/s1/chat", json={"prompt": "hello there"})
    env.fake.state.notes_reply = "I cannot do that"
    r = await c.post("/api/notes/from-chat", json={"session_id": "s1"})
    assert r.status_code == 400 and "usable notes" in str(r.json())


async def test_the_assistant_saves_a_note_and_sees_its_title_next_time(env):
    c = await env.signup("ann")
    await c.post("/api/sessions/s1/chat", json={"prompt": "keepnote please"})
    assert [n["title"] for n in (await c.get("/api/notes")).json()["notes"]] == ["Launch checklist"]
    await c.post("/api/sessions/s1/chat", json={"prompt": "hi again"})
    assert "#1: Launch checklist" in env.fake.state.calls[-1]["messages"][0]["content"]
    r = await c.post("/api/notes", json={"title": "My own", "body": "Written by hand."})
    assert r.status_code == 200 and (await c.get("/api/notes")).json()["notes"][0]["source"] == "user"


async def test_a_note_can_be_edited_and_a_clashing_title_is_refused(env):
    c = await env.signup("ann")
    other = await env.signup("bob")
    a = (await c.post("/api/notes", json={"title": "Salon plan", "body": "Booking app with a calendar"})).json()["note"]
    b = (await c.post("/api/notes", json={"title": "Prices", "body": "Haircut 500, colour 1500"})).json()["note"]
    r = await c.put(f"/api/notes/{a['id']}", json={"title": "Salon plan v2", "body": "Booking app, calendar and reminders"})
    assert r.status_code == 200
    shown = {n["id"]: n for n in (await c.get("/api/notes")).json()["notes"]}
    assert shown[a["id"]]["title"] == "Salon plan v2" and "reminders" in shown[a["id"]]["body"]
    clash = await c.put(f"/api/notes/{a['id']}", json={"title": "Prices", "body": "Something else entirely"})
    assert clash.status_code == 400 and "already have a note" in str(clash.json())
    assert (await c.put(f"/api/notes/{a['id']}", json={"title": "x", "body": "y"})).status_code == 400
    assert (await c.put("/api/notes/9999", json={"title": "Ghost note", "body": "No such note here"})).status_code == 404
    assert (await other.put(f"/api/notes/{a['id']}", json={"title": "Stolen", "body": "Not yours to edit"})).status_code == 404   # private to the owner
    assert shown[b["id"]]["title"] == "Prices"


async def test_writing_a_chat_up_twice_updates_the_same_note_and_says_so(env):
    c = await env.signup("ann")
    await c.post("/api/sessions/s1/chat", json={"prompt": "Let's plan a salon booking app with a calendar"})
    first = (await c.post("/api/notes/from-chat", json={"session_id": "s1"})).json()["notes"]
    again = (await c.post("/api/notes/from-chat", json={"session_id": "s1"})).json()["notes"]
    assert first[0]["updated"] is False and again[0]["updated"] is True and first[0]["id"] == again[0]["id"]
    assert len((await c.get("/api/notes")).json()["notes"]) == 1


async def test_a_reasoning_model_still_gets_its_notes_written(env):
    c = await env.signup("ann")
    await c.post("/api/sessions/s1/chat", json={"prompt": "Let's plan a salon booking app with a calendar"})
    env.fake.state.notes_reasoning = '{"notes":[{"title":"From the reasoning field","body":"The answer arrived outside the content."}]}'
    r = await c.post("/api/notes/from-chat", json={"session_id": "s1"})
    assert r.status_code == 200 and r.json()["notes"][0]["title"] == "From the reasoning field"
    env.fake.state.notes_reasoning = None
    env.fake.state.notes_first_empty = True          # empty first answer: it asks once more for the JSON alone
    r = await c.post("/api/notes/from-chat", json={"session_id": "s1"})
    assert r.status_code == 200 and r.json()["notes"][0]["title"] == "Salon app plan"
