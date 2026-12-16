"""Cut sections into passages of about kb_chunk_chars characters, and recognise versions by name.

Passages never mix two places: a passage is from ONE page, slide, sheet range or heading, so its
location is always exact. Long sections are cut at paragraph, then sentence, then word boundaries,
with kb_chunk_overlap characters repeated so a fact on a cut is not lost.
"""

import hashlib
import re
from pathlib import PurePosixPath

from assistant.knowledge.parsers import Section

_SENTENCE_END = re.compile(r"(?<=[.!?।])\s+")


def text_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).lower().encode("utf-8")).hexdigest()


def _pieces(text: str, size: int) -> list[str]:
    """Split text into parts no longer than size, at the gentlest boundary available."""
    if len(text) <= size:
        return [text]
    for pattern in (r"\n\s*\n", r"\n", None):
        parts = re.split(pattern, text) if pattern else _SENTENCE_END.split(text)
        if len(parts) > 1 and all(len(p) <= size for p in parts):
            return [p.strip() for p in parts if p.strip()]
        if len(parts) > 1:
            result = []
            for part in parts:
                result.extend(_pieces(part.strip(), size) if len(part) > size else [part.strip()])
            return [p for p in result if p]
    words, out, current = text.split(), [], ""
    for word in words:
        if current and len(current) + 1 + len(word) > size:
            out.append(current)
            current = word[:size]
        else:
            current = f"{current} {word}".strip()
    if current:
        out.append(current)
    return out


def chunk_sections(sections: list[Section], size: int, overlap: int) -> list[dict]:
    """[{text, location}] - neighbouring sections in the same place are packed together up to size."""
    passages: list[dict] = []
    for location in _in_order_locations(sections):
        texts = [s.text.strip() for s in sections if s.location == location and s.text.strip()]
        parts = []
        for text in texts:
            # pieces leave room for the overlap carried over from the previous passage
            parts.extend(_pieces(text, max(size - overlap - 1, size // 2)))
        current = ""
        for part in parts:
            if current and len(current) + 2 + len(part) > size:
                passages.append({"text": current, "location": location})
                tail = current[-overlap:] if overlap else ""
                tail = tail[tail.find(" ") + 1:] if " " in tail else tail
                current = f"{tail}\n{part}".strip() if tail and len(tail) + 1 + len(part) <= size else part
            else:
                current = f"{current}\n\n{part}".strip()
        if current:
            passages.append({"text": current, "location": location})
    for passage in passages:
        passage["text_hash"] = text_hash(passage["text"])
    return passages


def _in_order_locations(sections: list[Section]) -> list[str]:
    seen, order = set(), []
    for section in sections:
        if section.location not in seen:
            seen.add(section.location)
            order.append(section.location)
    return order


# ---------------------------------------------------------------- versions of the same document

_VERSION_MARKERS = [
    (r"\(\d+\)", "copy"),                              # report (1).md
    (r"(?:^|[-_ ])copy(?: of)?(?:[-_ ]\d+)?(?=$|[-_ ])", "copy"),
    (r"(?:^|[-_ ])(?:final[-_ ]?)+(?=$|[-_ ])", "final"),
    (r"(?:^|[-_ ])v(?:er(?:sion)?)?[-_ ]?(\d+(?:\.\d+)?)(?=$|[-_ ])", "v"),
    (r"(?:^|[-_ ])(\d{4}-\d{2}-\d{2}|\d{4}-\d{2}|20\d{2}|19\d{2})(?=$|[-_ ])", "date"),
    (r"(?:^|[-_ ])(?:draft|old|new|latest)(?=$|[-_ ])", "draft"),
]


def version_of(path: str) -> tuple[str, str]:
    """('alpha-project-charter', 'v2') for alpha-project-charter-v2.docx: the name without its version
    markers (the key two versions share) and the markers themselves (the label)."""
    stem = PurePosixPath(path).stem.lower().strip()
    labels = []
    key = stem
    for pattern, kind in _VERSION_MARKERS:
        for match in re.finditer(pattern, key):
            value = match.group(1) if match.groups() and match.group(1) else match.group(0).strip(" -_")
            labels.append(f"v{value}" if kind == "v" else value)
        key = re.sub(pattern, " ", key)
    key = re.sub(r"[-_ ]+", "-", key).strip("-") or stem
    return key, " ".join(labels)          # the folder is NOT part of the key: a new version may be elsewhere


def version_order(label: str, mtime_ns: int) -> tuple:
    """Sort key: newest last. Dates and v-numbers in the name win; otherwise the file's change time."""
    date = re.search(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", label)
    number = re.search(r"v(\d+(?:\.\d+)?)", label)
    return (date.group(0) if date else "", float(number.group(1)) if number else 0.0,
            "final" in label, mtime_ns)
