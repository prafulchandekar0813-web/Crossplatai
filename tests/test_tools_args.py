"""Tool arguments in the shapes weaker models really send."""
from llm_agent.tools import registry as R


def spec(name):
    return R.build_registry()[name] if hasattr(R, "build_registry") else R.registry()[name]


def check(name, args):
    s = spec(name)
    return R.validate_args(s, args), args


def test_edits_sent_as_text_with_raw_line_breaks_are_read():
    text = '[{"old": "a = 1\nb = 2", "new": "a = 3\nb = 4"}]'                  # a real line break inside the string is invalid strict JSON
    err, args = check("patch_file", {"path": "x.py", "edits": text})
    assert err is None and args["edits"] == [{"old": "a = 1\nb = 2", "new": "a = 3\nb = 4"}]


def test_edits_sent_with_python_quotes_are_read():
    err, args = check("patch_file", {"path": "x.py", "edits": "[{'old': 'a', 'new': 'b'}]"})
    assert err is None and args["edits"] == [{"old": "a", "new": "b"}]


def test_one_edit_split_into_pieces_is_joined():
    err, args = check("patch_file", {"path": "x.py", "edits": [{"old": "a"}, {"new": "b"}, {"replace_all": False}]})
    assert err is None and args["edits"] == [{"old": "a", "new": "b", "replace_all": False}]
    err, args = check("patch_file", {"path": "x.py", "edits": [{"old": "a", "new": "b"}, {"old": "c", "new": "d"}]})        # two whole edits stay two
    assert err is None and len(args["edits"]) == 2
    err, args = check("patch_files", {"files": [{"path": "x.py", "edits": [{"old": "a"}, {"new": "b"}]}]})
    assert err is None and args["files"][0]["edits"] == [{"old": "a", "new": "b"}]


def test_cut_off_text_gets_a_message_that_says_what_to_do():
    err, _ = check("patch_file", {"path": "x.py", "edits": '[{"old": "abc", "new": "de'})
    assert "cut off" in err and "write_file" in err
