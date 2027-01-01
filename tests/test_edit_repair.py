"""Edits as the models really send them (from a system report): unescaped quotes inside text-form arrays, pieces of one edit, a missing 'new'."""
import json

import pytest

from llm_agent.tools.file_manager import WorkspaceError, WorkspaceFiles
from llm_agent.tools.registry import build_registry, validate_args, _salvage_edits

PATCH = build_registry()["patch_file"]


def test_text_form_edits_with_unescaped_quotes_are_read():
    text = ('[{"old": "x = \\"a\\"\\nprint(1)", "new": "x = "a"\\nprint("hi")\\n@app.after_request\\ndef f(r):\\n    r.headers["X"] = "1"\\n    return r", "replace_all": false},'
            ' {"old": "b", "new": ""}]')
    args = {"path": "app.py", "edits": text}
    assert validate_args(PATCH, args) is None
    assert args["edits"][0]["old"] == 'x = "a"\nprint(1)' and 'print("hi")' in args["edits"][0]["new"] and args["edits"][0]["replace_all"] is False
    assert args["edits"][1] == {"old": "b", "new": ""}


def test_a_reply_that_was_really_cut_off_is_still_reported_as_cut_off():
    assert _salvage_edits('[{"old": "abc", "new": "de') is None
    args = {"path": "a.py", "edits": '[{"old": "abc", "new": "de'}
    assert "could not be read" in validate_args(PATCH, args)


def test_valid_and_split_edits_still_work():
    args = {"path": "a.py", "edits": json.dumps([{"old": "a"}, {"new": "b"}, {"replace_all": True}])}
    assert validate_args(PATCH, args) is None and args["edits"] == [{"old": "a", "new": "b", "replace_all": True}]
    args = {"path": "a.py", "edits": '[{"old": "a",\n"new": "b"}]'}                       # a raw line break in the text
    assert validate_args(PATCH, args) is None and args["edits"] == [{"old": "a", "new": "b"}]


def test_a_missing_new_is_named_and_nothing_is_changed(tmp_path):
    ws = WorkspaceFiles(str(tmp_path))
    ws.write("a.txt", "hello world\n")
    with pytest.raises(WorkspaceError) as e:
        ws.patch("a.txt", [{"old": "hello"}])
    assert "no 'new'" in str(e.value) and "nothing was changed" in str(e.value)
    assert ws.read("a.txt")["content"].startswith("hello world")
