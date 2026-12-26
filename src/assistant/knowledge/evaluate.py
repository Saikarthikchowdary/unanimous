"""A tracked quality score for retrieval, on a question set the user writes from their own documents.

Question set (JSON):

    {"name": "seed-documents",
     "questions": [
       {"id": "leave-2026", "question": "How many days of annual leave do we get?",
        "assistant": "documents",                       # whose reach to use (optional)
        "expect": {"sources": ["lumora-leave-policy-2026.pdf"],   # the end of the right file's path
                   "contains": ["24 days"]}},                      # words the right passage holds
       {"id": "nothing", "question": "What is the wifi password at the Pune office?",
        "expect": {"none": true}},                     # the documents do not say: must find nothing
       {"id": "stay-out", "question": "What was my tax refund?",
        "expect": {"none": true, "never": ["accountant/"]}}       # must never come from these paths
     ]}

Scored WITHOUT a language model (free, repeatable, fast - gap log G91):
  hit@k      a right file is among the passages given to the assistant
  recall@k   share of the right files found (questions needing several documents)
  MRR        1 / position of the first right passage (1.0 = it came first)
  evidence   the expected words appear in what was found
  no-answer  for "none" questions: correctly reports NOT IN THE DOCUMENTS
  leaks      passages from a "never" path or outside the assistant's reach (must be 0)

One score 0-100: answerable questions count hit 50% + MRR 25% + evidence 25%; "none" questions
count 100 when nothing was found; any leak makes that question 0. Every run is stored with the
settings it used, so `knowledge eval` can say what got better or worse than the previous run.
"""

import hashlib
import json
from pathlib import Path

from assistant.services.errors import InvalidInput


def load_questions(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise InvalidInput(f"no question set at {path}") from None
    except json.JSONDecodeError as exc:
        raise InvalidInput(f"{path} is not valid JSON: {exc}") from None
    return check_questions(data, str(path), Path(path).stem)


def check_questions(data, where: str = "question set", default_name: str = "my-questions") -> dict:
    """The same rules for a file and for the set kept in the app (UI M6, gap U-B12)."""
    questions = data.get("questions") if isinstance(data, dict) else None
    if not isinstance(questions, list) or not questions:
        raise InvalidInput(f"{where}: expected {{\"name\": ..., \"questions\": [...]}}")
    ids = set()
    for item in questions:
        if not isinstance(item, dict) or not item.get("id") or not item.get("question") or "expect" not in item:
            raise InvalidInput(f"{where}: every question needs id, question and expect: {item!r:.120}")
        if not isinstance(item["expect"], dict):
            raise InvalidInput(f"{where}: expect must be an object: {item['id']!r}")
        if item["id"] in ids:
            raise InvalidInput(f"{where}: question id {item['id']!r} is used twice")
        ids.add(item["id"])
    return {"name": data.get("name") or default_name, "questions": questions,
            "hash": hashlib.sha256(json.dumps(questions, sort_keys=True).encode()).hexdigest()[:16]}


def _matches(path: str, wanted: str) -> bool:
    path, wanted = path.lower(), wanted.strip().replace("\\", "/").lower()
    return path == wanted or path.endswith("/" + wanted) or path.endswith(wanted)


def score_question(item: dict, result: dict, reach: list[str]) -> dict:
    expect = item["expect"]
    passages = result["passages"] if result["enough"] else []
    paths = [p["path"] for p in passages]
    leaks = [p["path"] for p in passages if any(_matches(p["path"], n) or n.lower() in p["path"].lower()
                                                 for n in expect.get("never", []))]
    leaks += [p["path"] for p in result["passages"] if p["workspace"] not in reach]
    row = {"id": item["id"], "question": item["question"], "found": paths[:10], "enough": result["enough"],
           "best_relevance": result["best_relevance"], "leaks": sorted(set(leaks))}
    if expect.get("none"):
        row.update({"kind": "none", "correct_none": not result["enough"]})
        row["score"] = 0.0 if leaks else (100.0 if not result["enough"] else 0.0)
        return row
    sources = expect.get("sources", [])
    ranks = [n for n, path in enumerate(paths, start=1) if any(_matches(path, s) for s in sources)]
    found_sources = {s for s in sources if any(_matches(p, s) for p in paths)}
    text = "\n".join(p["text"] for p in passages).lower()
    contains = expect.get("contains", [])
    evidence = (sum(1 for w in contains if w.lower() in text) / len(contains)) if contains else (1.0 if ranks else 0.0)
    hit = 1.0 if ranks else 0.0
    mrr = 1.0 / ranks[0] if ranks else 0.0
    recall = len(found_sources) / len(sources) if sources else hit
    row.update({"kind": "answer", "hit": hit, "mrr": round(mrr, 3), "recall": round(recall, 3),
                "evidence": round(evidence, 3), "first_right_rank": ranks[0] if ranks else None})
    row["score"] = 0.0 if leaks else round(100 * (0.5 * hit + 0.25 * mrr + 0.25 * evidence), 1)
    return row


def summarise(rows: list[dict]) -> dict:
    answer = [r for r in rows if r["kind"] == "answer"]
    none = [r for r in rows if r["kind"] == "none"]

    def mean(values):
        values = list(values)
        return round(sum(values) / len(values), 3) if values else None

    return {"score": round(sum(r["score"] for r in rows) / len(rows), 1) if rows else 0.0,
            "questions": len(rows), "answerable": len(answer), "unanswerable": len(none),
            "hit_at_k": mean(r["hit"] for r in answer), "recall_at_k": mean(r["recall"] for r in answer),
            "mrr": mean(r["mrr"] for r in answer), "evidence": mean(r["evidence"] for r in answer),
            "no_answer_correct": mean(1.0 if r["correct_none"] else 0.0 for r in none),
            "leaks": sum(len(r["leaks"]) for r in rows)}


def compare(current: dict, previous: dict | None) -> dict | None:
    """What changed since the previous run on the same question set: per score, and per question."""
    if previous is None:
        return None
    deltas = {}
    for key, value in current["scores"].items():
        old = previous["scores"].get(key)
        if isinstance(value, (int, float)) and isinstance(old, (int, float)):
            deltas[key] = round(value - old, 3)
    before = {r["id"]: r["score"] for r in previous["results"]}
    better = [r["id"] for r in current["results"] if r["id"] in before and r["score"] > before[r["id"]]]
    worse = [r["id"] for r in current["results"] if r["id"] in before and r["score"] < before[r["id"]]]
    changed_settings = {k: (previous["settings_used"].get(k), v) for k, v in current["settings_used"].items()
                        if previous["settings_used"].get(k) != v}
    same_questions = previous["question_set_hash"] == current["question_set_hash"]
    verdict = "better" if deltas.get("score", 0) > 0 else "worse" if deltas.get("score", 0) < 0 else "the same"
    return {"previous_run": previous["id"], "previous_at": previous["started_at"], "score_change": deltas.get("score"),
            "verdict": verdict, "changes": deltas, "better": better, "worse": worse,
            "settings_changed": changed_settings, "same_questions": same_questions}
