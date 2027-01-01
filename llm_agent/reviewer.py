"""A second pair of eyes on a built app: a quality checklist, the measurements and (when the model can see) screenshots go to a reviewer model,
which answers with a short list of concrete fixes. The builder applies them; it does not grade its own work."""
import json
import re
from typing import Any, Dict, List

RUBRIC = """You are a strict senior product designer reviewing an app a junior built. You are given the app's brief, what is on each screen, objective layout measurements and sometimes screenshots.
Grade it against this checklist and list only REAL problems you can see in the material (never invent; never praise):
1. First impression: one clear purpose and one main action visible without scrolling; a headline that says what the business offers.
2. Visual hierarchy: sizes and weights lead the eye (headline > section title > body); not everything the same size.
3. Spacing and alignment: even gaps, consistent margins, nothing cramped, nothing cut off or leaving the screen.
4. Consistency: one set of corner radii, one button style, one icon style, colours from the palette only.
5. Contrast and legibility: text readable on its background (4.5:1), body text at least 14 px, tap targets at least 44 px.
6. Pictures: every product, hero and banner has a real picture or a drawn one; none empty or stretched; no photo hides the text on it.
7. Words: specific, benefit-led and short; no placeholder text (Lorem, Item 1, Product name, TODO, Click here); prices with a currency; buttons start with a verb.
8. Navigation: header and footer hold only what is needed; Contact, About and similar are sections reached by anchors, not extra tabs; the footer fits on screen.
9. Completeness: empty states, sold-out or unavailable states, and a way to reach the business (call, map or message).
10. Trust: opening hours, address or phone, and a consistent brand name.
Answer with ONLY this JSON (no prose, no code fence):
{"score": <1-10, 10 = ready for a paying customer>, "verdict": "pass" | "fix", "summary": "<one sentence>", "fixes": [{"where": "<platform, page, element id or area>", "problem": "<what is wrong, with the number or text you saw>", "fix": "<the exact change: element, field and new value>", "severity": "high" | "medium" | "low"}]}
Give at most 8 fixes, most important first. If the score is 8 or more and no fix is high severity, the verdict is "pass" and fixes may be empty."""


def _json_with_score(raw: str) -> Dict[str, Any]:
    """The first JSON object in the text that has a score. Handles reasoning text before it (<think>...</think>), code fences and chatter around it."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I)
    raw = re.sub(r"```(?:json)?", "", raw)
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", raw):
        try:
            obj, _ = dec.raw_decode(raw[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and "score" in obj:
            return obj
    m = re.search(r"score\W{0,6}(\d+(?:\.\d+)?)\s*(?:/|out of)\s*10", raw, re.I)           # last resort: "Score: 7/10" in plain words
    return {"score": float(m.group(1)), "summary": raw.strip()[:200]} if m else {}


def parse(text: str) -> Dict[str, Any]:
    """The reviewer's answer as a clean dict; anything unusable is reported as such, never guessed."""
    data = _json_with_score((text or "").strip())
    if not isinstance(data, dict) or "score" not in data:
        return {}
    try:
        score = max(1, min(10, int(round(float(data.get("score"))))))
    except (TypeError, ValueError):
        return {}
    fixes: List[Dict[str, str]] = []
    for f in (data.get("fixes") or [])[:8]:
        if isinstance(f, dict) and (f.get("problem") or f.get("fix")):
            sev = str(f.get("severity") or "medium").lower()
            fixes.append({"where": str(f.get("where") or "")[:80], "problem": str(f.get("problem") or "")[:240], "fix": str(f.get("fix") or "")[:240],
                          "severity": sev if sev in ("high", "medium", "low") else "medium"})
    verdict = "pass" if score >= 8 and not any(f["severity"] == "high" for f in fixes) else "fix"
    return {"score": score, "verdict": verdict, "summary": str(data.get("summary") or "")[:200], "fixes": fixes}


def prompt_text(brief: Dict[str, Any], summary: Dict[str, Any], layout: Dict[str, Any], words: List[str] = ()) -> str:
    findings = (layout or {}).get("findings") or []
    return ("APP BRIEF:\n" + json.dumps(brief or {}, ensure_ascii=False)[:2500]
            + "\n\nWHAT IS ON THE SCREENS (model summary):\n" + json.dumps(summary, ensure_ascii=False)[:9000]
            + "\n\nALL WORDS ON THE SCREENS (check the copy):\n" + " | ".join(w for w in words if w)[:3500]
            + "\n\nLAYOUT MEASUREMENTS (from a real browser; empty = nothing wrong measured):\n" + ("\n".join(f"- {f}" for f in findings[:30]) if findings else "none")
            + ("\n\n(The browser could not run, so nothing was measured.)" if layout and not layout.get("available", True) else ""))
