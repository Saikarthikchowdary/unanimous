"""M7 test helpers: a scripted model that answers each workflow step by its 'STEP: <name>' marker
(parallel steps arrive in any order, so answering by position would be flaky), and simple fake
analysts that read the material in the prompt, so the answers fit the input."""

import json
import re
from collections import defaultdict, deque

from assistant.llm.fake import Fail, ToolCall

STEP = re.compile(r"^STEP: (\w+)")
TURN = re.compile(r"^\[(\d+)\] ([^:]+): (.*)$", re.MULTILINE)


def message_text(message) -> str:
    content = message.content
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return str(content)


class Brain:
    """script.default for workflow steps. brain.then(step, *answers) queues answers for a step;
    brain.on(step, handler) answers every later call; an answer may be a dict (sent as JSON), a
    string, Fail(kind), or a function of (messages) returning one of those."""

    def __init__(self, script, fallback=None):
        self.handlers: dict = {}
        self.queues: dict = defaultdict(deque)
        self.calls: list[str] = []
        self.fallback = fallback
        script.default = self

    def on(self, step: str, handler) -> "Brain":
        self.handlers[step] = handler
        return self

    def then(self, step: str, *answers) -> "Brain":
        self.queues[step].extend(answers)
        return self

    def count(self, step: str) -> int:
        return self.calls.count(step)

    def __call__(self, messages):
        found = STEP.match(message_text(messages[0])) if messages else None
        if found is None:
            return self.fallback(messages) if self.fallback else "OK."
        step = found.group(1)
        self.calls.append(step)
        answer = self.queues[step].popleft() if self.queues[step] else self.handlers.get(step, {"problems": []})
        if callable(answer) and not isinstance(answer, (Fail, ToolCall)):
            answer = answer(messages)
        if isinstance(answer, (dict, list)):
            answer = json.dumps(answer)
        return answer


# ---------------------------------------------------------------- a fake meeting analyst

_WILL = re.compile(r"\bI(?:'ll| will) (.+?)(?:\s+by (\w+(?: \w+)?))?[.!]?$", re.IGNORECASE)


def analyse_segment(messages) -> dict:
    """Reads the numbered turns in the prompt: 'I'll X [by Y]' is an action owned by the speaker,
    'agreed'/'decided' a decision, '... is done' a finished item; lines with numbers are statements."""
    text = message_text(messages[-1])
    result = {"decisions": [], "actions": [], "done": [], "topics": [], "statements": []}
    for number, speaker, said in TURN.findall(text):
        number, speaker = int(number), speaker.strip()
        will = _WILL.search(said)
        if will:
            result["actions"].append({"text": will.group(1).strip(" ."), "owner": "me", "said_by": speaker,
                                      "turn": number, "quote": said, "due": f"by {will.group(2)}" if will.group(2) else None})
        if re.search(r"\b(agreed|decided)\b", said, re.IGNORECASE):
            result["decisions"].append({"text": said.strip("."), "speaker": speaker, "turn": number, "quote": said})
        if re.search(r"\b(is|are) (done|finished)\b|\bhave (sent|finished)\b", said, re.IGNORECASE):
            result["done"].append({"text": said.strip("."), "said_by": speaker, "turn": number, "quote": said})
        if re.search(r"\d", said):
            result["statements"].append({"speaker": speaker, "turn": number, "quote": said, "point": said[:40]})
        for topic in ("beacon", "budget", "launch", "vendor"):
            if topic in said.lower():
                result["topics"].append(f"{topic}")
    return result


def summarise_meeting(messages) -> dict:
    text = message_text(messages[-1])
    decisions = re.findall(r"^- (.+) \([^)]*\)$", text.split("Decisions:")[1].split("Action items:")[0], re.MULTILINE) \
        if "Decisions:" in text else []
    return {"summary": "Summary. " + " ".join(decisions) + " Actions were agreed."}


def meeting_brain(script) -> Brain:
    brain = Brain(script)
    brain.on("meeting_segment", analyse_segment)
    brain.on("meeting_summary", summarise_meeting)
    brain.on("meeting_critique", {"problems": []})
    brain.on("meeting_revise", summarise_meeting)
    return brain


TRANSCRIPT_WEEK1 = """Title: Beacon weekly sync - week 1
Date: 2026-03-03
[00:00:05] Omar: Morning all. Let's start with the Beacon launch.
[00:00:20] Priya: We agreed to move the Beacon launch to April 14.
[00:01:02] Omar: I'll send the Beacon extract by Friday.
Asha: Sounds good, the budget is 42000 for this quarter.
Asha: I'll sort out the vendor contract.
[00:03:10] Priya: Actually, I'll send the Beacon extract instead, Omar is busy.
Omar: Fine by me.
"""

TRANSCRIPT_WEEK2 = """Title: Beacon weekly sync - week 2
Date: 2026-03-10
Omar: Quick one today.
Asha: The vendor contract is done, signed yesterday.
Priya: Sorry for the delay. I'll send the Beacon extract by Monday.
Omar: We decided to keep the budget at 42000.
"""
