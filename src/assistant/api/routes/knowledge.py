"""M6 routes (documents), under /api/v2 only.

    sources    GET /knowledge/sources, POST /knowledge/sources {name, workspace, path, exclude}
               GET/PATCH/DELETE /knowledge/sources/{name}
               POST /knowledge/sources/{name}/index[?full=true]   -> 202 + a job (progress, cancel, retry: /jobs)
               GET /knowledge/sources/{name}/pending              what the next run would do (reads no file)
    documents  GET /knowledge/documents?source=&status=           (unreadable files with the reason)
               GET /knowledge/documents/{id}                      with its passages
    search     GET /knowledge/search?q=&assistant=&k=             hybrid retrieval, every rank explained
    conflicts  GET /knowledge/conflicts, POST /knowledge/conflicts/{id}/dismiss|decide|reopen
    index      GET /knowledge/status, POST /knowledge/check, POST /knowledge/repair[?rebuild=true]
    quality    POST /knowledge/eval {questions?, label}, GET /knowledge/eval/runs, GET /knowledge/eval/runs/{id}
               GET/PUT /knowledge/eval/questions                  the question set kept in the app (UI M6)

Asking questions: POST /assistants/documents|research|tables/chat (M5 routes); the reply's data
lists the sources it used.
"""

from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from assistant.api.http import idempotent, json_response
from assistant.api.routes.background import _job
from assistant.api.routes.records import IDEMPOTENCY_KEY
from assistant.api.security import require_token


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceCreate(Strict):
    name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    workspace: str = Field(description="a workspace from config.toml (the M3 boundary)")
    path: str = Field(default="", description="a folder inside the workspace; empty = the whole workspace")
    exclude: list[str] = Field(default=[], description="folders or patterns to stay out of, e.g. 'accountant', "
                                                        "'*.bak'")


class SourceChange(Strict):
    exclude: list[str]


class DismissConflict(Strict):
    note: str = Field(default="", max_length=2000)


class EvalStart(Strict):
    questions: str | None = Field(default=None, description="path of a question-set JSON file on this computer; "
                                                             "leave out to use the set kept in the app")
    label: str = Field(default="", max_length=200)


class DecideConflict(Strict):
    correct: Literal["a", "b"]
    note: str = Field(default="", max_length=2000)


class Expect(Strict):
    sources: list[str] = []
    contains: list[str] = []
    none: bool = False
    never: list[str] = []


class SavedQuestion(Strict):
    id: str = Field(min_length=1, max_length=80)
    question: str = Field(min_length=1, max_length=2000)
    assistant: str | None = None
    expect: Expect


class QuestionSet(Strict):
    name: str = Field(default="my-questions", min_length=1, max_length=100)
    questions: list[SavedQuestion] = Field(min_length=1, max_length=500)


def services(request: Request):
    return request.app.state.services


def build_knowledge_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    # ---------------- sources ----------------
    @router.get("/knowledge/sources", tags=["knowledge"], summary="The folders that are indexed")
    def list_sources(request: Request):
        return json_response(200, services(request).knowledge.sources())

    @router.post("/knowledge/sources", status_code=201, tags=["knowledge"],
                 summary="Choose a folder (inside a workspace) to index")
    def add_source(request: Request, body: SourceCreate):
        return json_response(201, services(request).knowledge.add_source(body.name, body.workspace, body.path,
                                                                         body.exclude))

    @router.get("/knowledge/sources/{name}", tags=["knowledge"], summary="One source with its document counts")
    def get_source(request: Request, name: str):
        return json_response(200, services(request).knowledge.source(name))

    @router.patch("/knowledge/sources/{name}", tags=["knowledge"],
                  summary="Change what to stay out of (applies at the next indexing run)")
    def change_source(request: Request, name: str, body: SourceChange):
        return json_response(200, services(request).knowledge.update_source(name, body.exclude))

    @router.delete("/knowledge/sources/{name}", tags=["knowledge"],
                   summary="Forget a source and its index (the files are not touched)")
    def remove_source(request: Request, name: str):
        return json_response(200, services(request).knowledge.remove_source(name))

    @router.post("/knowledge/sources/{name}/index", status_code=202, tags=["knowledge"],
                 summary="Index the folder in the background: only what changed (full=true: read everything)")
    def index_source(request: Request, name: str, full: bool = False,
                     idempotency_key: str | None = IDEMPOTENCY_KEY):
        def action():
            job, created = services(request).knowledge.index(name, full)
            return 202, {**_job(job), "already_queued": not created}, {"Location": f"/api/v2/jobs/{job['id']}"}
        return idempotent(request, {"source": name, "full": full}, action)

    @router.get("/knowledge/sources/{name}/pending", tags=["knowledge"],
                summary="What the next indexing run would do: new, changed and gone files (reads no file)")
    def pending(request: Request, name: str):
        return json_response(200, services(request).knowledge.pending_changes(name))

    # ---------------- documents ----------------
    @router.get("/knowledge/documents", tags=["knowledge"],
                summary="Every file found, with its status (unreadable ones say why)")
    def list_documents(request: Request, source: str | None = None,
                       status: Literal["indexed", "copy", "empty", "scanned", "unreadable", "unsupported",
                                       "too_big", "changing", "pending"] | None = None):
        return json_response(200, services(request).knowledge.documents(source, status))

    @router.get("/knowledge/documents/{doc_id}", tags=["knowledge"], summary="One document and its passages")
    def get_document(request: Request, doc_id: str):
        return json_response(200, services(request).knowledge.document(doc_id))

    # ---------------- search ----------------
    @router.get("/knowledge/search", tags=["knowledge"],
                summary="Find passages (keyword + meaning, fused, re-ranked); each says why it ranked there")
    def search(request: Request, q: str = Query(min_length=1, max_length=2000),
               assistant: str | None = Query(default=None, description="search within this assistant's reach"),
               k: int | None = Query(default=None, ge=1, le=30)):
        return json_response(200, services(request).knowledge.search(q, assistant=assistant, k=k))

    # ---------------- contradictions ----------------
    @router.get("/knowledge/conflicts", tags=["knowledge"],
                summary="Possible contradictions between documents (never resolved silently)")
    def conflicts(request: Request, status: Literal["open", "dismissed", "a_correct", "b_correct", "all"] = "open"):
        return json_response(200, services(request).knowledge.conflicts(None if status == "all" else status))

    @router.post("/knowledge/conflicts/{conflict_id}/decide", tags=["knowledge"],
                 summary="Say which document is right (both statements stay visible; answers use the choice)")
    def decide(request: Request, conflict_id: int, body: DecideConflict):
        return json_response(200, services(request).knowledge.decide_conflict(conflict_id, body.correct, body.note))

    @router.post("/knowledge/conflicts/{conflict_id}/reopen", tags=["knowledge"],
                 summary="Undo a decision or a dismissal: the contradiction is open again")
    def reopen(request: Request, conflict_id: int):
        return json_response(200, services(request).knowledge.reopen_conflict(conflict_id))

    @router.post("/knowledge/conflicts/{conflict_id}/dismiss", tags=["knowledge"],
                 summary="Mark a contradiction as seen and not a problem (with a note)")
    def dismiss(request: Request, conflict_id: int, body: DismissConflict):
        return json_response(200, services(request).knowledge.dismiss_conflict(conflict_id, body.note))

    # ---------------- the index itself ----------------
    @router.get("/knowledge/status", tags=["knowledge"],
                summary="The state of the index: sources, pending changes, unusable files, models, reach")
    def status(request: Request):
        return json_response(200, services(request).knowledge.status())

    @router.post("/knowledge/check", tags=["knowledge"], summary="Look for damage in the index")
    def check(request: Request):
        return json_response(200, services(request).knowledge.check())

    @router.post("/knowledge/repair", tags=["knowledge"],
                 summary="Fix damage (rebuild=true: empty the index and read every file again)")
    def repair(request: Request, rebuild: bool = False):
        return json_response(200, services(request).knowledge.repair(rebuild))

    # ---------------- quality score ----------------
    @router.post("/knowledge/eval", tags=["knowledge"],
                 summary="Score retrieval on a question set; compares with the previous run")
    def evaluate(request: Request, body: EvalStart):
        path = Path(body.questions) if body.questions else None
        return json_response(200, services(request).knowledge.evaluate(path, body.label))

    @router.get("/knowledge/eval/questions", tags=["knowledge"], summary="The question set kept in the app")
    def get_questions(request: Request):
        return json_response(200, services(request).knowledge.question_set())

    @router.put("/knowledge/eval/questions", tags=["knowledge"],
                summary="Replace the question set kept in the app (scored by POST /knowledge/eval with no file)")
    def put_questions(request: Request, body: QuestionSet):
        return json_response(200, services(request).knowledge.save_question_set(body.model_dump(exclude_none=True)))

    @router.get("/knowledge/eval/runs", tags=["knowledge"], summary="Earlier quality scores, newest first")
    def eval_runs(request: Request, limit: int = Query(default=20, ge=1, le=500)):
        return json_response(200, services(request).knowledge.eval_runs(limit))

    @router.get("/knowledge/eval/runs/{run_id}", tags=["knowledge"], summary="One scoring, question by question")
    def eval_run(request: Request, run_id: int):
        return json_response(200, services(request).knowledge.eval_run(run_id))

    return router
