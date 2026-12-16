"""Find statements in two documents that are about the same thing but give different numbers or dates.

How (no model call, so it is free, repeatable and testable - gap log G90):
 1. For each new passage, take the passages in OTHER documents whose meaning vectors are closest.
 2. Compare them sentence by sentence. Two sentences are "about the same thing" when most of their
    words are shared (kb_conflict_overlap, default half), at least two of them.
 3. If both state values (numbers, amounts, percentages, dates) and the values differ, that is a
    POSSIBLE contradiction: both sentences are stored with where they are.
Nothing is resolved: the user (and the assistant's answer) sees both, with each document's version
and date, and decides. Exact copies are not compared (they cannot disagree).
"""

import re

import numpy as np

from assistant.storage.knowledge import STOP_WORDS

_SENTENCES = re.compile(r"(?<=[.!?;।])\s+|\n+")
_WORDS = re.compile(r"[a-zÀ-ɏऀ-ॿ][a-zÀ-ɏऀ-ॿ'-]+")
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
_VALUE = re.compile(                                   # dates first, so "1 Jan 2025" stays one value
    r"\b\d{4}-\d{2}-\d{2}\b"
    rf"|\b\d{{1,2}}\s{_MONTH}(?:\s\d{{4}})?|\b{_MONTH}\s\d{{1,2}}(?:,?\s\d{{4}})?"
    r"|(?:(?:rs\.?|inr|usd|eur|gbp|[₹$€£])\s?)?\d{1,3}(?:[,\d]{0,12})(?:\.\d+)?\s?"
    r"(?:%|percent|per cent|days?|weeks?|months?|years?|hours?|hrs?|mins?|minutes?|k\b|m\b|lakhs?|crores?|"
    r"million|billion|units?|people|users?|seats?|licen[cs]es?)?",
    re.IGNORECASE)
NEIGHBOURS = 8
_YEAR = re.compile(r"^(?:fy)?(?:19|20)\d{2}$")
MIN_SIMILARITY = 0.35
PER_DOCUMENT_PAIR = 3                  # templated documents must not flood the list
_BARE = re.compile(r"^\d[\d.]*$")
# A bare number (no unit, no currency, no date) is a value only after a word that states it:
# "team size is 4", "a total of 12". After a noun it is a label: "plot 5", "Observation 6", "day 3".
_STATING = {"is", "are", "was", "were", "be", "been", "of", "to", "at", "by", "about", "approximately",
            "around", "only", "total", "now", "than", "from", "=", ":", "-"}
_PREVIOUS = re.compile(r"([A-Za-z]+|[=:\-])\s*$")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCES.split(text) if 12 <= len(s.strip()) <= 600]


def content_words(sentence: str) -> set[str]:
    return {w for w in _WORDS.findall(sentence.lower()) if w not in STOP_WORDS and len(w) > 2}


def values(sentence: str) -> list[str]:
    found = []
    for match in _VALUE.finditer(sentence):
        value = re.sub(r"\s+", " ", match.group(0).strip().lower()).replace(",", "")
        if not value or not any(ch.isdigit() for ch in value):
            continue
        if _BARE.match(value):
            before = _PREVIOUS.search(sentence[:match.start()])
            if before is None or before.group(1).lower() not in _STATING:
                continue                                  # a label such as "plot 5", not a stated value
        found.append(value)
    return found


def is_table_passage(text: str) -> bool:
    """Passages made from table rows (parsers.table_sections) hold data, not statements."""
    return text.startswith("Columns: ")


def compare_sentences(first: str, second: str, min_overlap: float) -> dict | None:
    words_a, words_b = content_words(first), content_words(second)
    shared = words_a & words_b
    if len(shared) < 2:
        return None
    if len(shared) / max(1, len(words_a | words_b)) < min_overlap:
        return None
    # A year on its own ("policy 2025" vs "policy 2026") names a version; it is not a disagreement.
    values_a = [v for v in values(first) if not _YEAR.match(v)]
    values_b = [v for v in values(second) if not _YEAR.match(v)]
    if not values_a or not values_b or set(values_a) == set(values_b):
        return None
    if set(values_a) <= set(values_b) or set(values_b) <= set(values_a):
        return None                     # one only adds detail to the other: not a disagreement
    return {"statement_a": first, "statement_b": second, "values_a": values_a, "values_b": values_b,
            "subject": " ".join(sorted(shared)[:8])}


def find_for(store, new_chunk_ids: list[int], all_workspaces: list[str], model: str, min_overlap: float) -> list[dict]:
    """Possible contradictions between these (new) passages and passages of other documents."""
    if not new_chunk_ids or not all_workspaces:
        return []
    ids, matrix = store.vectors(all_workspaces, model)
    if not len(ids):
        return []
    info = store.chunks(list(new_chunk_ids))
    new_vectors = store.chunk_vectors(list(new_chunk_ids))
    found, seen, per_pair = [], set(), {}
    for chunk_id in new_chunk_ids:
        if chunk_id not in info or chunk_id not in new_vectors:
            continue
        mine = info[chunk_id]
        if is_table_passage(mine["text"]):
            continue
        sims = matrix @ new_vectors[chunk_id]
        order = np.argsort(-sims)[: NEIGHBOURS * 3]
        candidates = [int(ids[i]) for i in order if sims[i] >= MIN_SIMILARITY and int(ids[i]) != chunk_id]
        others = store.chunks(candidates)
        checked = 0
        for other_id in candidates:
            other = others.get(other_id)
            if other is None or other["document_id"] == mine["document_id"] or other["text_hash"] == mine["text_hash"]:
                continue
            if other["file_hash"] and other["file_hash"] == mine["file_hash"]:
                continue
            if is_table_passage(other["text"]):
                continue
            documents = tuple(sorted((mine["document_id"], other["document_id"])))
            checked += 1
            if checked > NEIGHBOURS:
                break
            for first in sentences(mine["text"]):
                for second in sentences(other["text"]):
                    hit = compare_sentences(first, second, min_overlap)
                    if hit is None:
                        continue
                    pair = (min(chunk_id, other_id), max(chunk_id, other_id), hit["subject"])
                    if pair in seen or per_pair.get(documents, 0) >= PER_DOCUMENT_PAIR:
                        continue
                    seen.add(pair)
                    per_pair[documents] = per_pair.get(documents, 0) + 1
                    found.append({"chunk_a": chunk_id, "chunk_b": other_id, **hit})
    return found
