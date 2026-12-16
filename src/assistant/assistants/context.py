"""What of a conversation is sent to the model each turn (models remember nothing between calls).

The whole history is kept in the database (readable offline, kept after a restart). What is SENT is:
  1. the newest whole turns that fit in `llm_context_tokens` (a turn = a user message and the replies
     to it; never cut in half; the newest turn always goes, even when it alone is larger);
  2. a summary of everything older, made once by a small model (llm_summary_model) and stored, then
     extended only when more turns drop out (not re-made every turn: that would cost every time);
  3. the user's own sentences from the dropped part that look like rules, preferences or requests to
     remember ("never...", "always...", "I prefer...", "remember..."), word for word. A summary can
     lose things; these cannot be lost by shortening;
  4. what the user asked to remember (memories), and scheduling rules, which are enforced by code.
Token counts are estimated (about 4 characters per token): no tokenizer download (ground rules).
"""

import re

IMPORTANT = re.compile(
    r"\b(remember|never|always|from now on|i prefer|prefer|please don'?t|do not|don'?t ever|make sure|"
    r"every (?:day|week|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|i like|i hate)\b", re.I)
MAX_IMPORTANT = 20


def estimate_tokens(text: str) -> int:
    return len(text) // 4 + 4


def message_tokens(message: dict) -> int:
    return estimate_tokens(message["content"]) + estimate_tokens(action_notes(message))


def action_notes(message: dict) -> str:
    """Short notes of what the assistant changed in that turn, so the model knows it did it."""
    actions = (message.get("data") or {}).get("actions") or []
    if not actions:
        return ""
    return "\n".join(f"[done: {a['summary']}]" for a in actions if a.get("summary"))


def split_turns(messages: list[dict]) -> list[list[dict]]:
    turns: list[list[dict]] = []
    for message in messages:
        if message["role"] == "user" or not turns:
            turns.append([message])
        else:
            turns[-1].append(message)
    return turns


def fit(messages: list[dict], budget_tokens: int) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): the newest whole turns that fit in the budget, and everything older."""
    turns = split_turns([m for m in messages if m["role"] in ("user", "assistant")])
    kept: list[list[dict]] = []
    used = 0
    for turn in reversed(turns):
        size = sum(message_tokens(m) for m in turn)
        if kept and used + size > budget_tokens:
            break
        kept.insert(0, turn)
        used += size
    dropped_turns = turns[:len(turns) - len(kept)]
    return [m for t in kept for m in t], [m for t in dropped_turns for m in t]


def important_lines(dropped: list[dict]) -> list[str]:
    lines = []
    for message in dropped:
        if message["role"] != "user":
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n", message["content"]):
            if IMPORTANT.search(sentence) and sentence.strip():
                lines.append(sentence.strip()[:300])
    return lines[-MAX_IMPORTANT:]


def transcript(messages: list[dict]) -> str:
    parts = []
    for message in messages:
        notes = action_notes(message)
        parts.append(f"{message['role'].upper()}: {message['content']}" + (f"\n{notes}" if notes else ""))
    return "\n\n".join(parts)
