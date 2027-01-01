"""The assistant builds anything legal: the prompt refuses only illegal or harmful requests (core/prompts.py)."""
from llm_agent.config import SystemConfig
from llm_agent.core import prompts


def _text(shell=True):
    cfg = SystemConfig()
    cfg.shell_enabled = shell
    return prompts.build_system_prompt(cfg, "orchestrator", "", "u", False, [], [])


def test_policy_allows_everything_legal_and_lists_refusals():
    t = _text()
    assert "WHAT YOU MAY BUILD" in t
    for word in ("malware", "phishing", "scams and fake reviews", "minors", "weapons", "illegal drugs", "stalking"):
        assert word in t
    assert "Never refuse a request because of how it is built" in t
    assert "gambling" not in t.lower()


def test_customer_accounts_allowed_with_hashed_passwords():
    t = _text()
    assert "hashed" in t and "never plain text" in t
    assert "we never store an app's end-user accounts" not in t
    assert "never build an owner login" not in t.lower()
    assert "sign-up and sign-in for the app's own customers" in t


def test_kit_is_optional_and_lock_is_for_kit_apps_only():
    t = _text()
    assert "ONLY with app_view and app_edit" not in t
    assert "When the request does not fit the kit" in t
    assert "locked for kit apps only" in t


def test_not_flask_only():
    assert "safest choice" not in _text()


def test_developer_mode_adds_the_engineering_method_and_can_be_switched_off():
    on = _text()
    for word in ("DEVELOPER MODE", "DESIGN NOTE", "RULES ARE DATA", "PEOPLE", "PERMISSIONS", "REVIEW YOURSELF", "pro and con", "plan_until"):
        assert word in on, word
    assert "you may start from one" in on and "Every app with screens: call use_skill" not in on
    cfg = SystemConfig()
    cfg.shell_enabled = True
    cfg.developer_mode = False
    off = prompts.build_system_prompt(cfg, "orchestrator", "", "u", False, [], [])
    assert "DEVELOPER MODE" not in off and "Every app with screens: call use_skill" in off
    assert "WHAT YOU MAY BUILD" in off                                       # the legal-only policy never depends on the switch


def test_just_build_it_no_longer_forces_a_second_confirmation():
    t = _text()
    assert "say your assumptions in one line and build" in t and "and confirm anyway" not in t


async def test_developer_mode_is_an_admin_setting(env):
    assert env.settings.effective.developer_mode is True                       # on by default
    env.settings.update({"developer_mode": False})
    assert env.settings.effective.developer_mode is False
    env.settings.update({"developer_mode": True})
    assert env.settings.effective.developer_mode is True
