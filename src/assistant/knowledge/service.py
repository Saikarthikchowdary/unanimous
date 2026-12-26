"""KnowledgeService: the one object the API, the CLI, the job and the assistants use for documents.

    add_source / sources / remove_source     which folders (inside workspaces) are indexed
    index(source)                             queue a `knowledge.index` job (M4: progress, cancel, resume)
    search(question, assistant=...)           hybrid retrieval within that assistant's reach
    reach(assistant)                          the workspaces an assistant may search (the M3 boundary)
    conflicts / dismiss_conflict              possible contradictions between documents
    status / check / repair                   the state of the index; finding and fixing damage
    evaluate / eval_runs                      the tracked quality score
"""

import re
import time
from pathlib import Path

from assistant import observability
from assistant.knowledge import evaluate as evaluation
from assistant.knowledge.indexer import Indexer
from assistant.knowledge.models import LocalModels, ModelsMissing
from assistant.knowledge.retrieval import Retriever
from assistant.knowledge.tables import TableEngine
from assistant.services.errors import Conflict, InvalidInput, KnowledgeUnavailable, NotFound, ServiceError
from assistant.services.records import storage_errors

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")


def _overlap(first: str, second: str) -> bool:
    """Two folders of one workspace ('' = all of it) overlap when one is the other or inside it."""
    first, second = first.strip("/").lower(), second.strip("/").lower()
    return (not first or not second or first == second or first.startswith(second + "/")
            or second.startswith(first + "/"))


class KnowledgeService:
    def __init__(self, services, settings_provider, models=None):
        self.services = services
        self.store = services.store.knowledge
        self.settings = settings_provider
        settings = settings_provider()
        self.models = models or LocalModels(Path(settings.data_dir) / "models", settings.kb_embedding_model,
                                            settings.kb_reranker_model)
        self.indexer = Indexer(self)
        self.retriever = Retriever(self)
        self.tables = TableEngine(self)

    # ---------------- models ----------------

    def require_models(self):
        problem = self.models.problem()
        if problem:
            raise KnowledgeUnavailable(problem)
        return self.models

    # ---------------- reach: the M3 boundary, per assistant ----------------

    def all_workspaces(self) -> list[str]:
        """Workspaces that are configured now AND have a source (a removed workspace is out of reach)."""
        configured = set(self.services.boundary.names())
        return sorted({s["workspace"] for s in self.store.sources()} & configured)

    def reach(self, assistant: str | None) -> list[str]:
        everything = self.all_workspaces()
        access = self.settings().kb_access
        if assistant is None or assistant not in access:
            return everything
        return [w for w in access[assistant] if w in everything]

    # ---------------- sources ----------------

    def add_source(self, name: str, workspace: str, path: str = "", exclude: list[str] | None = None) -> dict:
        if not _NAME.match(name or ""):
            raise InvalidInput("name: letters, digits, '-' or '_' (max 40)")
        folder = self.services.boundary.resolve(workspace, path or "")       # outside / hidden -> not found
        if not folder.is_dir():
            raise InvalidInput(f"{path!r} is a file, not a folder")
        relative = self.services.boundary.relative(workspace, folder)
        relative = "" if relative == "." else relative
        clean = [p.strip() for p in (exclude or []) if p and p.strip()]
        for other in self.store.sources():
            if other["workspace"] == workspace and other["name"] != name and _overlap(other["path"], relative):
                # two sources over the same files would take the documents from each other on every run
                raise Conflict(f"{workspace}/{relative or '(whole workspace)'} overlaps source {other['name']!r} "
                               f"({workspace}/{other['path'] or '(whole workspace)'}); use exclude on one of them")
        with storage_errors():
            try:
                source = self.store.add_source(name, workspace, relative, clean)
            except Exception as exc:
                if "already exists" in str(exc):
                    raise Conflict(str(exc)) from None
                raise
        observability.record("knowledge.source_added", source=name, workspace=workspace)
        return self._with_counts(source)

    def update_source(self, name: str, exclude: list[str] | None = None) -> dict:
        with storage_errors():
            source = self.store.update_source(name, exclude=[p.strip() for p in (exclude or []) if p.strip()])
        return self._with_counts(source)

    def remove_source(self, name: str) -> dict:
        with storage_errors():
            removed = self.store.delete_source(name)
        observability.record("knowledge.source_removed", source=name, documents=removed)
        return {"source": name, "documents_forgotten": removed}

    def source(self, name: str) -> dict:
        with storage_errors():
            return self._with_counts(self.store.source(name))

    def sources(self) -> list[dict]:
        return [self._with_counts(s) for s in self.store.sources()]

    def _with_counts(self, source: dict) -> dict:
        counts: dict = {}
        for doc in self.store.documents(source=source["name"]):
            counts[doc["status"]] = counts.get(doc["status"], 0) + 1
        reachable = source["workspace"] in self.services.boundary.names()
        return {**source, "documents": counts, "workspace_configured": reachable}

    # ---------------- indexing (a background job) ----------------

    def index(self, name: str, full: bool = False) -> tuple[dict, bool]:
        with storage_errors():
            self.store.source(name)
        self.require_models()
        job, created = self.services.jobs.enqueue("knowledge.index", {"source": name, "full": bool(full)},
                                                  dedupe_key=f"knowledge:{name}", note=f"index {name}")
        with storage_errors():
            self.store.update_source(name, last_job_id=job["id"])
        return job, created

    def run_index(self, ctx) -> dict:
        """The job handler's body (jobs/handlers.py)."""
        payload = ctx.payload
        return self.indexer.run(payload["source"], ctx, full=bool(payload.get("full")))

    def pending_changes(self, name: str) -> dict:
        """Without reading any file: what the next run would have to do (new, changed, gone)."""
        source = self.store.source(name)
        files = self.indexer.list_files(source)
        docs = {d["path"]: d for d in self.store.documents(source=name)}
        new = [p for p in files if p not in docs]
        changed = [p for p, st in files.items() if p in docs and (docs[p]["size"], docs[p]["mtime_ns"])
                   != (st.st_size, st.st_mtime_ns)]
        gone = [p for p in docs if p not in files]
        return {"new": sorted(new), "changed": sorted(changed), "gone": sorted(gone),
                "up_to_date": not (new or changed or gone)}

    # ---------------- documents ----------------

    def documents(self, source: str | None = None, status: str | None = None) -> list[dict]:
        return self.store.documents(source=source, status=status)

    def document(self, doc_id: str) -> dict:
        with storage_errors():
            doc = self.store.document(doc_id)
            return {**doc, "passages": self.store.chunks_of(doc_id)}

    # ---------------- searching ----------------

    def search(self, question: str, assistant: str | None = None, k: int | None = None,
               workspaces: list[str] | None = None) -> dict:
        reach = self.reach(assistant) if workspaces is None else [w for w in workspaces
                                                                    if w in self.reach(assistant)]
        try:
            result = self.retriever.search(question, reach, k)
        except ModelsMissing as exc:
            raise KnowledgeUnavailable(str(exc)) from None
        observability.record("knowledge.search", assistant=assistant, enough=result["enough"],
                             passages=len(result["passages"]), best=result["best_relevance"], ms=result["ms"])
        return {**result, "assistant": assistant}

    # ---------------- contradictions ----------------

    def conflicts(self, status: str | None = "open", assistant: str | None = None) -> list[dict]:
        return self.store.conflicts(status=status, workspaces=self.reach(assistant))

    def dismiss_conflict(self, conflict_id: int, note: str = "") -> dict:
        with storage_errors():
            return self.store.set_conflict_status(conflict_id, "dismissed", note)

    def decide_conflict(self, conflict_id: int, correct: str, note: str = "") -> dict:
        """The user says which side is right ('a' or 'b'). Both statements stay; answers use the choice."""
        if correct not in ("a", "b"):
            raise InvalidInput("correct: 'a' or 'b'")
        with storage_errors():
            return self.store.set_conflict_status(conflict_id, f"{correct}_correct", note)

    def reopen_conflict(self, conflict_id: int) -> dict:
        with storage_errors():
            return self.store.set_conflict_status(conflict_id, "open", "")

    # ---------------- the state of the index; damage ----------------

    def status(self) -> dict:
        sources = []
        for source in self.sources():
            try:
                pending = self.pending_changes(source["name"])
                pending = {k: (len(v) if isinstance(v, list) else v) for k, v in pending.items()}
            except ServiceError as exc:
                pending = {"error": exc.message}
            sources.append({**source, "pending": pending})
        problems = [{"path": d["path"], "workspace": d["workspace"], "status": d["status"], "reason": d["problem"]}
                    for d in self.store.documents() if d["status"] not in ("indexed", "copy")]
        return {**self.store.status(), "sources": sources, "unusable_files": problems,
                "models": self.models.describe(), "reach": {name: self.reach(name) for name in
                                                            ("documents", "research", "tables")}}

    def check(self) -> dict:
        dims = None
        if self.models.problem() is None:
            try:
                dims = int(self.models.embedder.dims)
            except Exception:                       # noqa: BLE001 - checking must not fail on the model
                dims = None
        problems = self.store.check(dims)
        return {"ok": not problems, "problems": problems}

    def repair(self, rebuild: bool = False) -> dict:
        """Fix what check() found. The files are the truth, so anything can be rebuilt from them:
        the keyword index from the passages; broken documents (or everything) by reading the files again."""
        started = time.monotonic()
        before = self.store.check()
        done = {}
        if rebuild:
            self.store.wipe()
            done["wiped"] = True
        else:
            done["keyword_rows_rebuilt"] = self.store.rebuild_keyword_index()
            done["documents_to_read_again"] = self.store.mark_for_reindex(broken_only=True)
            dims = self.check()["problems"]
            if any(p["problem"] == "vectors_from_another_model" for p in dims):
                done["documents_to_read_again"] += self.store.mark_for_reindex()
        jobs = []
        if self.models.problem() is None:
            for source in self.store.sources():
                job, _ = self.index(source["name"])
                jobs.append(job["id"])
        observability.record("knowledge.repaired", rebuild=rebuild, problems_before=len(before),
                             ms=round((time.monotonic() - started) * 1000))
        return {"problems_before": before, "done": done, "index_jobs": jobs}

    # ---------------- quality score ----------------

    def question_set(self) -> dict:
        """The question set kept in the app (UI M6): {name, questions, hash}; empty until saved."""
        saved = self.store.get_state("question_set")
        return saved or {"name": "my-questions", "questions": [], "hash": None}

    def save_question_set(self, data: dict) -> dict:
        checked = evaluation.check_questions(data)
        with storage_errors():
            self.store.set_state("question_set", checked)
        return checked

    def evaluate(self, questions_path: Path | None = None, label: str = "") -> dict:
        if questions_path is None:
            question_set = self.store.get_state("question_set")
            if not question_set or not question_set.get("questions"):
                raise InvalidInput("no saved question set: add questions first (PUT /knowledge/eval/questions)")
        else:
            question_set = evaluation.load_questions(questions_path)
        settings = self.settings()
        rows = []
        for item in question_set["questions"]:
            assistant = item.get("assistant", "documents")
            result = self.search(item["question"], assistant=assistant)
            rows.append(evaluation.score_question(item, result, self.reach(assistant)))
        scores = evaluation.summarise(rows)
        used = {"kb_top_k": settings.kb_top_k, "kb_candidates": settings.kb_candidates,
                "kb_min_relevance": settings.kb_min_relevance, "kb_chunk_chars": settings.kb_chunk_chars,
                "kb_chunk_overlap": settings.kb_chunk_overlap, "embedding_model": self.models.embedding_name,
                "reranker_model": self.models.reranker_name, "index_generation": self.store.generation()}
        previous = next(iter(self.store.eval_runs(limit=1, question_set=question_set["name"])), None)
        run = self.store.add_eval_run({"question_set": question_set["name"], "question_set_hash": question_set["hash"],
                                       "settings_used": used, "scores": scores, "results": rows, "label": label})
        observability.record("knowledge.evaluated", question_set=question_set["name"], score=scores["score"],
                             leaks=scores["leaks"])
        return {**run, "compared_with_previous": evaluation.compare(run, previous)}

    def eval_runs(self, limit: int = 20) -> list[dict]:
        return [{k: v for k, v in r.items() if k != "results"} for r in self.store.eval_runs(limit)]

    def eval_run(self, run_id: int) -> dict:
        for run in self.store.eval_runs(limit=1000):
            if run["id"] == run_id:
                return run
        raise NotFound(f"no evaluation run {run_id}")
