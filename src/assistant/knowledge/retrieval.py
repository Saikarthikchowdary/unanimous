"""Find the passages that answer a question - only from the workspaces the asker may reach.

Four steps (each result keeps its rank at every step: "why did this rank here?"):

 1. KEYWORD search  - SQLite FTS5 with BM25: exact words, names, codes, numbers. Good at "Veridian
                      MSA clause 7", bad at "holiday allowance" when the text says "annual leave".
 2. MEANING search  - the question's vector against every passage vector (cosine similarity).
                      Good at different wording, bad at exact codes and rare names.
 3. FUSION (RRF)    - Reciprocal Rank Fusion: each passage scores 1/(60 + rank) in each list, summed.
                      Uses only the ranks, so the two very different score scales need no tuning,
                      and a passage near the top of BOTH lists wins.
 4. RE-RANKING      - the cross-encoder reads the question and each candidate passage TOGETHER and
                      gives 0..1 "does this answer it". Slower, so only for the fused candidates.

Then: exact duplicate passages are shown once ("also in: ..."); passages below kb_min_relevance are
dropped; if nothing is left, the answer is "not in the documents" (with the closest passages, marked
as not matching). Each passage says whether its file changed or vanished since it was indexed, which
other versions of the document exist (and which is newest), and which contradictions touch it.
"""

import time
from datetime import datetime
from pathlib import PurePosixPath

import numpy as np

from assistant.knowledge.chunking import version_order
from assistant.services.errors import ServiceError

RRF_K = 60

# a contradiction stays in answers until the user dismisses it; once they mark which document is right
# (UI M6, gap U-B13), the model is told their decision instead of being asked to show both
DECIDED_OR_OPEN = ("open", "a_correct", "b_correct")


def explain_rank(item: dict) -> str:
    parts = []
    if item["keyword_rank"]:
        parts.append(f"keyword #{item['keyword_rank']}")
    else:
        parts.append("not found by keywords")
    if item["meaning_rank"]:
        parts.append(f"meaning #{item['meaning_rank']} (similarity {item['meaning_score']:.2f})")
    else:
        parts.append("not in the meaning top list")
    parts.append(f"fused #{item['fused_rank']}")
    parts.append(f"re-ranker relevance {item['relevance']:.2f}")
    return ", ".join(parts)


class Retriever:
    def __init__(self, knowledge_service):
        self.ks = knowledge_service
        self.store = knowledge_service.store

    def search(self, question: str, workspaces: list[str], k: int | None = None) -> dict:
        started = time.monotonic()
        settings = self.ks.settings()
        k = k or settings.kb_top_k
        question = (question or "").strip()
        if not question:
            raise ServiceError("ask something")
        models = self.ks.require_models()
        if not workspaces:
            return self._empty(question, workspaces, "this assistant may not reach any workspace with documents")
        candidates = settings.kb_candidates

        # 1. keywords
        keyword = self.store.keyword_search(question, workspaces, candidates)
        keyword_rank = {cid: rank for rank, (cid, _) in enumerate(keyword, start=1)}
        keyword_score = dict(keyword)

        # 2. meaning
        ids, matrix = self.store.vectors(workspaces, models.embedder.name)
        meaning_rank, meaning_score = {}, {}
        if len(ids):
            query = models.embedder.embed([question])[0]
            sims = matrix @ query
            order = np.argsort(-sims)[:candidates]
            for rank, index in enumerate(order, start=1):
                meaning_rank[int(ids[index])] = rank
                meaning_score[int(ids[index])] = float(sims[index])

        # 3. fusion
        fused = {}
        for cid in set(keyword_rank) | set(meaning_rank):
            fused[cid] = sum(1 / (RRF_K + ranks[cid]) for ranks in (keyword_rank, meaning_rank) if cid in ranks)
        fused_order = sorted(fused, key=lambda c: -fused[c])[:candidates]
        info = self.store.chunks(fused_order)
        fused_order = [c for c in fused_order if c in info and info[c]["workspace"] in workspaces]
        if not fused_order:
            return self._empty(question, workspaces, "no passage shares words or meaning with the question")

        # 4. re-ranking
        texts = [f"{info[c]['title']} | {info[c]['location']}\n{info[c]['text']}" for c in fused_order]
        relevance = models.reranker.score(question, texts)
        items = []
        for fused_rank, (cid, score) in enumerate(zip(fused_order, relevance), start=1):
            items.append({**info[cid], "relevance": round(float(score), 4), "fused_rank": fused_rank,
                          "rrf": round(fused[cid], 5), "keyword_rank": keyword_rank.get(cid),
                          "keyword_score": keyword_score.get(cid), "meaning_rank": meaning_rank.get(cid),
                          "meaning_score": round(meaning_score.get(cid, 0.0), 4)})
        items.sort(key=lambda i: (-i["relevance"], i["fused_rank"]))

        # the same passage text in several files (copies, drafts): show it once
        unique, seen = [], {}
        for item in items:
            if item["text_hash"] in seen:
                seen[item["text_hash"]]["also_in"].append(_where(item))
                continue
            item["also_in"] = []
            seen[item["text_hash"]] = item
            unique.append(item)
        for final_rank, item in enumerate(unique, start=1):
            item["final_rank"] = final_rank
            item["why"] = explain_rank(item)

        best = unique[0]["relevance"]
        matching = [i for i in unique if i["relevance"] >= settings.kb_min_relevance][:k]
        enough = bool(matching)
        shown = matching if enough else unique[:2]
        for item in shown:
            item["freshness"] = self._freshness(item)
        self._versions(shown, workspaces)
        # contradictions matter only for passages that answer; the closest non-answers carry none
        conflicts = ([c for c in self.store.conflicts(status=None, chunk_ids=[i["chunk_id"] for i in shown],
                                                      workspaces=workspaces) if c["status"] in DECIDED_OR_OPEN]
                     if enough else [])
        return {"question": question, "workspaces": workspaces, "enough": enough, "best_relevance": best,
                "min_relevance": settings.kb_min_relevance, "passages": [_public(i) for i in shown],
                "conflicts": conflicts, "considered": len(unique),
                "counts": {"keyword": len(keyword), "meaning": len(meaning_rank), "fused": len(fused_order)},
                "how": "keyword (FTS5 BM25) + meaning (embeddings) -> reciprocal rank fusion -> cross-encoder "
                       "re-ranking", "models": {"embedder": models.embedder.name, "reranker": models.reranker.name},
                "ms": round((time.monotonic() - started) * 1000, 1)}

    def _empty(self, question: str, workspaces: list[str], why: str) -> dict:
        settings = self.ks.settings()
        return {"question": question, "workspaces": workspaces, "enough": False, "best_relevance": 0.0,
                "min_relevance": settings.kb_min_relevance, "passages": [], "conflicts": [], "considered": 0,
                "counts": {"keyword": 0, "meaning": 0, "fused": 0}, "why_empty": why, "how": "", "models": {},
                "ms": 0.0}

    def _freshness(self, item: dict) -> str:
        """Is the file still what was indexed? (Answers must not quote a file that changed or vanished.)"""
        try:
            stat = self.ks.services.boundary.resolve(item["workspace"], item["path"]).stat()
        except (ServiceError, OSError):
            return "deleted since indexed"
        if (stat.st_size, stat.st_mtime_ns) != (item["size"], item["mtime_ns"]):
            return "changed since indexed (run indexing to refresh)"
        return "current"

    def _versions(self, items: list[dict], workspaces: list[str]) -> None:
        keys = {i["version_key"] for i in items if i["version_key"]}
        if not keys:
            return
        family: dict[str, list[dict]] = {}
        for doc in self.store.documents(workspaces=workspaces):
            if doc["version_key"] in keys and doc["status"] in ("indexed", "copy"):
                family.setdefault(doc["version_key"], []).append(doc)
        for item in items:
            members = family.get(item["version_key"], [])
            if len(members) < 2:
                item["versions"] = None
                continue
            members = sorted(members, key=lambda d: version_order(d["version_label"], d["mtime_ns"]))
            originals = [d for d in members if d["status"] == "indexed"]       # a copy is never "the newest"
            newest = (originals or members)[-1]
            item["versions"] = {
                "count": len(members),
                "this_is_newest": newest["path"] == item["path"],
                "newest": {"path": newest["path"], "label": newest["version_label"]},
                "all": [{"path": d["path"], "label": d["version_label"], "status": d["status"],
                         "modified": _date(d["mtime_ns"])} for d in members]}


def _where(item: dict) -> dict:
    return {"workspace": item["workspace"], "path": item["path"], "location": item["location"]}


def _date(mtime_ns: int) -> str | None:
    return datetime.fromtimestamp(mtime_ns / 1e9).date().isoformat() if mtime_ns else None


def _public(item: dict) -> dict:
    return {"chunk_id": item["chunk_id"], "document_id": item["document_id"], "workspace": item["workspace"],
            "path": item["path"], "name": PurePosixPath(item["path"]).name, "location": item["location"],
            "text": item["text"], "relevance": item["relevance"], "final_rank": item["final_rank"],
            "keyword_rank": item["keyword_rank"], "meaning_rank": item["meaning_rank"],
            "meaning_score": item["meaning_score"], "fused_rank": item["fused_rank"], "rrf": item["rrf"],
            "why": item["why"], "also_in": item["also_in"], "freshness": item.get("freshness"),
            "versions": item.get("versions"), "version_label": item["version_label"],
            "modified": _date(item["mtime_ns"])}
