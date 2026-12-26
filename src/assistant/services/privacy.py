"""UI M8: hide personal details before text leaves the machine, and put them back on the way in.

Each detail found in a conversation gets a label such as [EMAIL_1]; the same detail always gets the
same label in that conversation, so the model can still refer to it. The real values stay in the
local database (hidden_items) and are put back into the reply shown on screen.

Found by pattern (no model, nothing sent anywhere to find them): email addresses, phone numbers,
card numbers (Luhn-checked), IBANs and bank account numbers. Names and street addresses are not
detected (gap U98): a pattern cannot tell them apart from ordinary words reliably.

Some kinds may be un-hidden for one conversation (then they are sent as written); card and bank
numbers never are.
"""

import re

PATTERNS = [
    ("EMAIL", re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), 0),
    ("IBAN", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"), 0),
    ("ACCOUNT", re.compile(r"(?i)\b(?:account|a/c|acct|bank ref(?:erence)?)(?:\s*(?:no\.?|number|#))?\s*[:\-]?\s*"
                           r"([A-Z0-9]{8,18})\b"), 1),
    ("CARD", re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"), 0),
    ("PHONE", re.compile(r"(?<![\w+])\+?\d[\d ().-]{8,16}\d(?!\w)"), 0),
]
MAY_UNHIDE = {"EMAIL", "PHONE"}
LABEL = re.compile(r"\[(EMAIL|PHONE|CARD|IBAN|ACCOUNT)_\d+\]")


def _luhn(digits: str) -> bool:
    total, odd = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if odd:
            n = n * 2 - 9 if n > 4 else n * 2
        total, odd = total + n, not odd
    return total % 10 == 0


def _real(kind: str, value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if kind == "CARD":
        return 13 <= len(digits) <= 19 and _luhn(digits)
    if kind == "PHONE":
        if re.fullmatch(r"\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", value.strip()):      # a date, not a phone
            return False
        return 10 <= len(digits) <= 15
    return True


def find(text: str) -> list[tuple[str, str]]:
    """(kind, value) for each detail in the text, in order, without repeats."""
    found, taken = [], []
    for kind, pattern, group in PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span(group)
            value = match.group(group).strip()
            if any(s < end and start < e for s, e in taken) or not _real(kind, value):
                continue
            taken.append((start, end))
            if (kind, value) not in found:
                found.append((kind, value))
    return found


class PrivacyVault:
    def __init__(self, store):
        self.store = store                 # TrustStore

    def _items(self, conversation_id: str) -> list[dict]:
        return self.store.hidden(conversation_id)

    def mask(self, conversation_id: str | None, text: str, *, add: bool = True) -> str:
        if not conversation_id or not text:
            return text
        items = self._items(conversation_id)
        by_value = {i["value"]: i for i in items}
        counts = {}
        for i in items:
            counts[i["kind"]] = counts.get(i["kind"], 0) + 1
        if add:
            for kind, value in find(text):
                if value not in by_value:
                    counts[kind] = counts.get(kind, 0) + 1
                    by_value[value] = self.store.add_hidden(conversation_id, kind, f"[{kind}_{counts[kind]}]", value)
        for value in sorted(by_value, key=len, reverse=True):
            item = by_value[value]
            if not item["unhidden"]:
                text = text.replace(value, item["label"])
        return text

    def unmask(self, conversation_id: str | None, text: str) -> str:
        if not conversation_id or not text or "[" not in text:
            return text
        labels = {i["label"]: i["value"] for i in self._items(conversation_id)}
        return LABEL.sub(lambda m: labels.get(m.group(0), m.group(0)), text)

    def unmask_value(self, conversation_id: str | None, value):
        if isinstance(value, str):
            return self.unmask(conversation_id, value)
        if isinstance(value, list):
            return [self.unmask_value(conversation_id, v) for v in value]
        if isinstance(value, dict):
            return {k: self.unmask_value(conversation_id, v) for k, v in value.items()}
        return value
