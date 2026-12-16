"""Scheduling rules the user stated ("never schedule anything on Fridays"), enforced by code.

A rule is a memory with category "scheduling_rule". The model saves it when the user says it; from
then on the calendar tools check every new or moved event against it themselves. So the rule holds
even when the conversation is long and the sentence that set it was shortened away, even after a
restart, and even when a model forgets it: the model is not trusted to remember.

Understood: a day of the week together with a "not" word, e.g.
  "never schedule anything on Fridays", "no meetings on friday", "keep Fridays free", "Fridays off".
Anything else is refused when saving, with an explanation, rather than kept and silently ignored.
"""

import re

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY = re.compile(r"\b(mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?s?\b", re.I)
_NEGATIVE = re.compile(r"\b(no|never|not|don'?t|do not|avoid|free|off|nothing)\b", re.I)


def blocked_days(text: str) -> set[int]:
    """Weekdays (0 = Monday) this rule keeps free; empty when the rule is not understood."""
    if not _NEGATIVE.search(text):
        return set()
    days = set()
    for match in _DAY.finditer(text):
        prefix = match.group(1).lower()[:3]
        days.add([d[:3] for d in WEEKDAYS].index(prefix))
    return days


def rule_violations(rules: list[dict], start_local) -> list[str]:
    """The rules a new or moved event starting at start_local (aware, user's zone) would break."""
    return [rule["content"] for rule in rules if start_local.weekday() in blocked_days(rule["content"])]
