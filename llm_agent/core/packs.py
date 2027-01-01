"""Tool packs: which tools (and which long rule blocks) go to the model on a given task.

Every model call carries the whole tool list and the system prompt. With all 40 tools and every rule about building apps that is about 17,000 tokens
before the conversation even starts, and a question like "explain this error" does not need the app builder's tools. So the orchestrator starts with a
core set and only the packs the request looks like it needs; the model can load more at any time with more_tools(packs=[...]), and calling a tool of a
pack that is not loaded loads it (with a note to call again). Workers always get everything they are allowed, as before.
"""
import re
from typing import Dict, FrozenSet, Iterable, List, Optional, Set, Tuple

# name -> (what it is for, tools). Anything not listed here is core: always sent.
PACKS: Dict[str, Tuple[str, List[str]]] = {
    "build": ("building, fixing, previewing and checking apps and sites: rules, brief, design, build and screen checks, photos, deploy",
              ["check_app_name", "app_brief", "design_direction", "check_build", "app_data_check", "app_look", "app_see", "app_review", "image_search"]),
    "kit": ("the section-kit editor for apps made from ready-made screens (app.model.json)", ["app_edit", "app_view"]),
    "web": ("searching and reading the web", ["web_search", "research_web", "read_url", "scrape_page"]),
    "code": ("finding and downloading code from GitHub, analysing a project", ["github_search", "github_clone", "analyze_project", "library_search"]),
}
TOOL_PACK: Dict[str, str] = {t: k for k, (_, tools) in PACKS.items() for t in tools}
BUILD_TOOLS = set(PACKS["build"][1]) | set(PACKS["kit"][1])

_BUILD = re.compile(r"\b(apps?|websites?|web ?sites?|web ?pages?|pages?|landing|ui|ux|screens?|front.?end|back.?end|api|database|db|login|log in|sign.?ups?|sign.?in|cart|checkout|shop|store|"
                    r"booking|bookings|dashboard|admin|deploy\w*|preview|builds?|build it|design\w*|layout|css|html|"
                    r"flask|react|game|tool|calculator|portfolio|blog|menu|form|button|style|responsive|mobile|android|windows|restaurant|caf[eé]|salon|gym|clinic|marketplace)\b", re.I)
_WEB = re.compile(r"https?://|www\.|\b(search|google|research|look ?up|latest|news|prices?|compare|find out|trending|current|today|online|docs?|documentation|how much)\b", re.I)
_CODE = re.compile(r"github|\brepos?\b|repository|clone|open.?source|\bgit\b|template|library", re.I)
_KIT = re.compile(r"section.?kit|ready.?made|app_edit|app_view|app\.model|set_chrome|design_library|sections?\b", re.I)
_PROJECT = re.compile(r"(^|[\s/])(app\.py|run\.json|package\.json|index\.html|server\.js|main\.py|manage\.json|app\.model\.json)\b", re.I)


def select(message: str, used_tools: Iterable[str] = (), workspace_names: Iterable[str] = ()) -> FrozenSet[str]:
    """Packs to start a task with, from the user's message, the tools used earlier in this chat and the files in the workspace. When unsure it includes the pack:
    a pack that was not needed costs some tokens, one that was needed and missing costs a round trip."""
    text, used, names = message or "", set(used_tools), list(workspace_names)
    on: Set[str] = set()
    has_project = any(_PROJECT.search(n) for n in names)
    if _BUILD.search(text) or used & set(PACKS["build"][1]) or (has_project and len(text) < 400):
        on.add("build")
    if used & set(PACKS["kit"][1]) or _KIT.search(text) or any("app.model.json" in n for n in names):
        on.add("kit")
    if on & {"build"} or _WEB.search(text) or used & set(PACKS["web"][1]):
        on.add("web")                                    # building starts with looking up what the app depends on
    if _CODE.search(text) or used & set(PACKS["code"][1]):
        on.add("code")
    return frozenset(on)


def allowed_tools(packs: Optional[Iterable[str]]) -> Optional[Set[str]]:
    """Names to hold back for this packs choice (the tools of every pack that is not on). None = hold nothing back."""
    if packs is None:
        return None
    on = set(packs)
    return {t for k, (_, tools) in PACKS.items() if k not in on for t in tools}


def pack_of(tool: str) -> Optional[str]:
    return TOOL_PACK.get(tool)
