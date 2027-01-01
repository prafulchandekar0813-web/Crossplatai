"""Context-window management: token estimates, history summarisation, in-task compaction, output truncation."""
import json
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from llm_agent.config import ContextConfig

COMPACTED_STUB = ('{"status":"compacted","note":"Older tool output was removed to save context; '
                  'call the tool again if you still need it."}')
STUB_PREFIX = '{"status":"compacted"'
HISTORY_FLOOR = 0.35  # share of summary_trigger_tokens that chat history may always use
EARLY_RATIO = 0.5        # past this share of the summary trigger, old big tool results are already replaced by notes
EARLY_KEEP = 6           # ...except the last few results, which the model is still working with
EARLY_MIN_CHARS = 2500   # ...and small results are not worth a note
Summarizer = Callable[[str], Awaitable[str]]


class ContextManager:
    def __init__(self, config: ContextConfig):
        self.config = config

    # ---- measuring -------------------------------------------------------------------------------
    @staticmethod
    def estimate_tokens(text: str) -> int:
        """Cheap, deliberately pessimistic estimate (~3 chars/token) that needs no tokenizer download."""
        return (len(text) + 2) // 3

    def message_tokens(self, msg: Dict[str, Any]) -> int:
        n = 6 + self.estimate_tokens(msg.get("content") or "")
        for call in msg.get("tool_calls") or []:
            fn = call.get("function", {})
            n += self.estimate_tokens(fn.get("name", "")) + self.estimate_tokens(fn.get("arguments", "") or "")
        return n

    def total_tokens(self, messages: List[Dict[str, Any]], extra: int = 0) -> int:
        return extra + sum(self.message_tokens(m) for m in messages)

    # ---- tool output -----------------------------------------------------------------------------
    def truncate_tool_output(self, content: str) -> str:
        limit = self.config.max_tool_output_length
        if len(content) <= limit:
            return content
        return content[:limit] + f"\n...[truncated: showing {limit} of {len(content)} characters]"

    # ---- chat history ----------------------------------------------------------------------------
    @staticmethod
    def merge_adjacent(messages: List[Dict[str, str]]) -> List[Dict[str, str]]:
        """Join consecutive messages of the same role (happens after a failed turn); strict chat templates need this."""
        out: List[Dict[str, str]] = []
        for m in messages:
            if out and out[-1]["role"] == m["role"]:
                out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n\n" + m["content"]}
            else:
                out.append({"role": m["role"], "content": m["content"]})
        while out and out[0]["role"] != "user":  # a conversation must start with the user
            out.pop(0)
        return out

    async def prepare_history(
        self,
        rows: List[Dict[str, Any]],
        summary: str,
        summarizer: Optional[Summarizer],
        reserved_tokens: int,
    ) -> Tuple[List[Dict[str, str]], str, Optional[Tuple[int, str]]]:
        """Decide what earlier conversation the model sees.

        rows: successful messages not yet covered by `summary` (oldest first; each has id/role/content).
        Returns (messages, summary_text, new_summary) where new_summary=(upto_id, text) if one was produced.
        Recent messages stay verbatim; once the history is too big, the older part is folded into the summary.
        """
        cfg = self.config
        window = cfg.sliding_window_messages
        # The prompt and tool list take a big, fixed share of the window. Chat history always keeps at least a third of the
        # trigger, otherwise a large prompt squeezed it to a single exchange and the assistant "forgot" after 3-4 messages.
        budget = max(512, int(cfg.summary_trigger_tokens * HISTORY_FLOOR), cfg.summary_trigger_tokens - reserved_tokens)
        new_summary: Optional[Tuple[int, str]] = None

        def size(rs):
            return sum(6 + self.estimate_tokens(r["content"]) for r in rs) + self.estimate_tokens(summary)

        older: List[Dict[str, Any]] = []
        recent = rows
        if len(rows) > window:
            older, recent = rows[:-window], rows[-window:]
        # Fold older messages into the summary when the whole history no longer fits.
        if older and size(rows) > budget:
            if summarizer is not None:
                transcript = "\n".join(f"{r['role'].upper()}: {r['content'][:2000]}" for r in older)
                try:
                    text = (await summarizer(
                        (f"Existing summary:\n{summary}\n\n" if summary else "") + f"New messages:\n{transcript}"
                    )).strip()
                except Exception:
                    text = ""
                if text:
                    summary = text[:4000]
                    new_summary = (older[-1]["id"], summary)
            # Whether or not summarising worked, older messages are no longer sent verbatim.
        elif older:
            recent = rows
        # Still too big (a few huge messages)? Drop the oldest recent ones, keep at least the last exchange.
        while len(recent) > 2 and size(recent) > budget:
            recent = recent[1:]
        return self.merge_adjacent(recent), summary, new_summary

    # ---- in-task compaction ----------------------------------------------------------------------
    @staticmethod
    def _calls_by_id(messages: List[Dict[str, Any]]) -> Dict[str, Tuple[str, str]]:
        out: Dict[str, Tuple[str, str]] = {}
        for m in messages:
            for c in m.get("tool_calls") or []:
                fn = c.get("function", {})
                out[c.get("id")] = (fn.get("name", ""), fn.get("arguments", "") or "")
        return out

    @staticmethod
    def _stub_for(call: Optional[Tuple[str, str]], old: str) -> str:
        """Say WHAT was shrunk. A bare "output removed" made the model read the same file again from the top, over and over."""
        if not call or not call[0]:
            return COMPACTED_STUB
        name, raw = call
        try:
            args = json.loads(raw) if raw else {}
        except ValueError:
            args = {}
        if not isinstance(args, dict):
            args = {}
        if name == "read_file":
            what = ", ".join(str(x) for x in (args.get("paths") or [args.get("path")]) if x)[:160] or "a file"
            where = f" from character {args['offset']}" if args.get("offset") else (f" lines {args.get('start_line')}-{args.get('end_line') or 'end'}" if args.get("start_line") else "")
            note = (f"You already read {what}{where} ({len(old):,} characters shown), but it was shrunk to save space. Do not read the whole file again: "
                    "use search_files to find the part you need, then read_file with start_line and end_line for just that part.")
        else:
            short = json.dumps(args, ensure_ascii=False)[:100] if args else ""
            note = f"Result of {name} {short} was shrunk to save space. Call it again only if you still need it."
        return json.dumps({"status": "compacted", "note": note}, ensure_ascii=False, separators=(",", ":"))

    def compact(self, messages: List[Dict[str, Any]], keep_recent_tools: int = 3, force: bool = False) -> Tuple[int, bool]:
        """Shrink old tool results in place once the trigger is crossed.

        Returns (number of messages compacted, still_over_hard_limit).
        """
        cfg = self.config
        total = self.total_tokens(messages)
        compacted = 0
        early = int(cfg.summary_trigger_tokens * EARLY_RATIO)
        if not force and early < total <= cfg.summary_trigger_tokens:
            # Every model call sends the whole history again, so a file read twenty calls ago is paid for twenty times. Past half the trigger, the big
            # results older than the last few are replaced by a note saying what they were (the model can read the part it needs again).
            calls = self._calls_by_id(messages)
            idx = [i for i, m in enumerate(messages) if m.get("role") == "tool" and not str(m.get("content") or "").startswith(STUB_PREFIX)]
            for i in idx[:-EARLY_KEEP]:
                if total <= early:
                    break
                old = messages[i].get("content") or ""
                if len(old) < EARLY_MIN_CHARS:
                    continue
                stub = self._stub_for(calls.get(messages[i].get("tool_call_id")), old)
                messages[i] = {**messages[i], "content": stub}
                total -= self.estimate_tokens(old) - self.estimate_tokens(stub)
                compacted += 1
        if force or total > cfg.summary_trigger_tokens:
            calls = self._calls_by_id(messages)
            idx = [i for i, m in enumerate(messages) if m.get("role") == "tool" and not str(m.get("content") or "").startswith(STUB_PREFIX)]
            for i in idx[:-keep_recent_tools] if keep_recent_tools else idx:
                if not force and total <= cfg.summary_trigger_tokens:
                    break
                old = messages[i].get("content") or ""
                if len(old) <= len(COMPACTED_STUB) + 20:
                    continue
                stub = self._stub_for(calls.get(messages[i].get("tool_call_id")), old)
                messages[i] = {**messages[i], "content": stub}
                total -= self.estimate_tokens(old) - self.estimate_tokens(stub)
                compacted += 1
        return compacted, total > cfg.max_context_tokens
