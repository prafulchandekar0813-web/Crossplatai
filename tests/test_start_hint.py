"""When an app that is running is not found, the error says why before it shows the log (from a real report: the start command set PORT= itself)."""
from llm_agent.shell import _start_hint

FLASK_LOG = " * Running on all addresses (0.0.0.0)\n * Running on http://127.0.0.1:5123\n * Running on http://10.29.132.38:5123"


def test_a_start_command_that_sets_its_own_port():
    h = _start_hint("DATA_DIR=~/x SECRET_KEY=k PORT=5123 python3 app.py", FLASK_LOG, 25207)
    assert "Remove PORT=" in h and "5123" in h and "25207" in h


def test_a_fixed_port_in_the_code():
    h = _start_hint("python3 app.py", FLASK_LOG, 25207)
    assert "fixed port" in h and "os.environ['PORT']" in h


def test_a_cd_into_the_project_folder():
    h = _start_hint("cd salonseat && python3 app.py", "bash: line 1: cd: salonseat: No such file or directory", 1)
    assert "do not cd into 'salonseat'" in h


def test_nothing_to_add_when_the_port_is_right():
    assert _start_hint("python3 app.py", " * Running on http://127.0.0.1:25207", 25207) == ""
