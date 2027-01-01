

def test_read_file_by_line_range(tmp_path):
    from llm_agent.tools.file_manager import WorkspaceFiles
    fm = WorkspaceFiles(tmp_path)
    fm.write("big.py", "\n".join(f"line {i}" for i in range(1, 1001)) + "\n")
    part = fm.read_lines("big.py", 500, 502)
    assert part["content"] == "  500| line 500\n  501| line 501\n  502| line 502"
    assert part["total_lines"] == 1000 and part["next_line"] == 503 and part["start_line"] == 500
    assert fm.read_lines("big.py", 990)["next_line"] is None and fm.read_lines("big.py", 990)["end_line"] == 1000      # no end: to the end of the file
    assert fm.read_lines("big.py", 1, None)["end_line"] == 400                                                         # default 400 lines
    capped = fm.read_lines("big.py", 1, 1000, max_chars=200)                                                           # size cap stops at a whole line
    assert capped["end_line"] < 40 and capped["next_line"] == capped["end_line"] + 1
    whole = fm.read("big.py", 0, 100)
    assert whole["total_lines"] == 1000 and whole["next_line"] == 14      # the line where the next character lies: continue by line or by character
