"""M7 routes (multi-step assistants, meetings, long-term memory), under /api/v2 only.

    runs        GET  /runs/kinds                                  what can be run, and with which input
                POST /runs {kind, input, apply, label, model}     -> 202 + the run (a background job)
                GET  /runs?kind=&status=                          newest first
                GET  /runs/compare?first=&second=                 two runs side by side
                GET  /runs/{id}                                   status, result, problems, progress, cost
                GET  /runs/{id}/steps                             every checkpoint: what finished, what is next
                GET  /runs/{id}/state?checkpoint_id=              the full state at a step (default: the latest)
                POST /runs/{id}/resume                            continue a failed or cancelled run from its last step
                POST /runs/{id}/cancel
                POST /runs/{id}/replay {checkpoint_id, apply, model}   a new run from that step (a preview unless
                                                                  apply; model: try another model)
                POST /runs/{id}/branch {checkpoint_id, changes, model}  a new run from that step, state changed
                GET  /runs/{id}/artifact                          the presentation file (self-contained HTML)
    meetings    GET  /meetings?series=, GET /meetings/trends?series=, GET /meetings/{id}
                GET  /commitments?status=&series=, POST /commitments/{id}/close
    memory      GET  /memories/{id}/why, POST /memories/{id}/confirm, PATCH /memories/{id} (If-Match)
                POST /memories/learn {conversation_id}, POST /memories/tidy  -> 202 + a job
                GET|PUT /memories/learning {paused}
                (list, add, forget: GET/POST /memories, DELETE /memories/{id}[?forever=true] - llm routes)

Progress while a run is under way: the live feed (GET /feed, /ws) topic "run" - queued, running,
step (each finished step), progress (inside a step, e.g. "part 2 of 3 analysed"), retrying,
failed, cancelled, finished.
"""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from assistant.api.http import etag, json_response, parse_if_match
from assistant.api.routes.background import _job
from assistant.api.security import require_token


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunStart(Strict):
    kind: Literal["meeting", "presentation", "email"]
    input: dict = Field(description="meeting: {transcript | workspace+path, title, date, series}; presentation: "
                                    "{topic | document_id | workspace+path, title, audience, slides, brand, notes}; "
                                    "email: {message | workspace+path, instructions}")
    apply: bool = Field(default=True, description="false: a preview - nothing is saved to meetings or tasks")
    label: str = Field(default="", max_length=200)
    model: str | None = Field(default=None, description="a model id; default: the default model")


class RunFork(Strict):
    checkpoint_id: str | None = Field(default=None, description="a step from GET /runs/{id}/steps; default: the first")
    apply: bool = False
    label: str = Field(default="", max_length=200)
    model: str | None = Field(default=None, description="run again with this model (default: the same as before)")


class RunBranch(RunFork):
    checkpoint_id: str
    changes: dict = Field(description="state values to change at that step (see GET /runs/{id}/state)")


class MemoryChange(Strict):
    content: str | None = Field(default=None, min_length=1, max_length=2000)
    category: str | None = None
    subject: str | None = Field(default=None, max_length=100)
    valid_until: date | None = None
    pinned: bool | None = None


class LearnRequest(Strict):
    conversation_id: str


class LearningSwitch(Strict):
    paused: bool


def services(request: Request):
    return request.app.state.services


HTML_POLICY = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; script-src 'unsafe-inline'; "
               "base-uri 'none'; form-action 'none'")


def build_workflow_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    # ---------------- runs ----------------
    @router.get("/runs/kinds", tags=["runs"], summary="The multi-step assistants that can be run")
    def run_kinds(request: Request):
        return json_response(200, [{"kind": w.kind, "description": w.description}
                                   for w in services(request).runs.workflows.values()])

    @router.post("/runs", status_code=202, tags=["runs"], summary="Start a run (it runs in the background)")
    def start_run(request: Request, body: RunStart):
        run = services(request).runs.start(body.kind, body.input, apply=body.apply, label=body.label, model=body.model)
        return json_response(202, run, {"Location": f"/api/v2/runs/{run['id']}"})

    @router.get("/runs", tags=["runs"], summary="Runs, newest first")
    def list_runs(request: Request, kind: str | None = None, status: str | None = None,
                  limit: int = Query(default=50, ge=1, le=500)):
        return json_response(200, services(request).runs.list(kind, status, limit))

    @router.get("/runs/compare", tags=["runs"], summary="Two runs side by side (e.g. a run and its replay)")
    def compare_runs(request: Request, first: str, second: str):
        return json_response(200, services(request).runs.compare(first, second))

    @router.get("/runs/{run_id}", tags=["runs"], summary="One run: status, result, problems, progress")
    def get_run(request: Request, run_id: str):
        return json_response(200, services(request).runs.get(run_id))

    @router.get("/runs/{run_id}/steps", tags=["runs"], summary="Every saved step of the run, oldest first")
    def run_steps(request: Request, run_id: str):
        return json_response(200, services(request).runs.steps(run_id))

    @router.get("/runs/{run_id}/state", tags=["runs"], summary="The run's full state at one step")
    def run_state(request: Request, run_id: str, checkpoint_id: str | None = None):
        return json_response(200, services(request).runs.state(run_id, checkpoint_id))

    @router.post("/runs/{run_id}/resume", status_code=202, tags=["runs"],
                 summary="Continue a failed or cancelled run from its last finished step")
    def resume_run(request: Request, run_id: str):
        return json_response(202, services(request).runs.resume(run_id))

    @router.post("/runs/{run_id}/cancel", tags=["runs"], summary="Stop a run (it can be resumed later)")
    def cancel_run(request: Request, run_id: str):
        return json_response(200, services(request).runs.cancel(run_id))

    @router.post("/runs/{run_id}/replay", status_code=202, tags=["runs"],
                 summary="Run again from a step, as a new run (a preview unless apply=true)")
    def replay_run(request: Request, run_id: str, body: RunFork):
        return json_response(202, services(request).runs.replay(run_id, body.checkpoint_id, apply=body.apply,
                                                                label=body.label, model=body.model))

    @router.post("/runs/{run_id}/branch", status_code=202, tags=["runs"],
                 summary="Run again from a step with part of the state changed, as a new run")
    def branch_run(request: Request, run_id: str, body: RunBranch):
        return json_response(202, services(request).runs.branch(run_id, body.checkpoint_id, body.changes,
                                                                apply=body.apply, label=body.label,
                                                                model=body.model))

    @router.get("/runs/{run_id}/artifact", tags=["runs"], summary="The file the run made (the presentation)")
    def run_artifact(request: Request, run_id: str, download: bool = False):
        path = services(request).runs.artifact(run_id)
        headers = {"Content-Security-Policy": HTML_POLICY, "X-Content-Type-Options": "nosniff"}
        return FileResponse(path, media_type="text/html; charset=utf-8", headers=headers,
                            filename=f"presentation-{run_id}.html" if download else None)

    # ---------------- meetings ----------------
    @router.get("/meetings", tags=["meetings"], summary="Analysed meetings (by date)")
    def list_meetings(request: Request, series: str | None = None):
        return json_response(200, services(request).meetings.meetings(series))

    @router.get("/meetings/trends", tags=["meetings"],
                summary="Across meetings: topics over time, slipping commitments, owner changes, what is open")
    def meeting_trends(request: Request, series: str | None = None):
        return json_response(200, services(request).meetings.trends(series))

    @router.get("/meetings/{meeting_id}", tags=["meetings"], summary="One meeting, its commitments, who said what")
    def get_meeting(request: Request, meeting_id: str):
        return json_response(200, services(request).meetings.meeting(meeting_id))

    @router.get("/commitments", tags=["meetings"], summary="Promises made in meetings, followed until closed")
    def list_commitments(request: Request, status: Literal["open", "done"] | None = None, series: str | None = None):
        return json_response(200, services(request).meetings.commitments(status=status, series=series))

    @router.post("/commitments/{commitment_id}/close", tags=["meetings"], summary="Close a commitment (and its task)")
    def close_commitment(request: Request, commitment_id: str):
        return json_response(200, services(request).meetings.close(commitment_id))

    # ---------------- memory (M7 additions) ----------------
    @router.get("/memories/learning", tags=["memory"], summary="Is learning from conversations on or paused?")
    def learning_status(request: Request):
        return json_response(200, services(request).memories.learning_status())

    @router.put("/memories/learning", tags=["memory"], summary="Pause or restart learning from conversations")
    def set_learning(request: Request, body: LearningSwitch):
        return json_response(200, services(request).memories.set_learning(body.paused))

    @router.post("/memories/learn", status_code=202, tags=["memory"],
                 summary="Learn from a conversation now (a background job)")
    def learn(request: Request, body: LearnRequest):
        svc = services(request)
        svc.assistants.conversation(body.conversation_id)              # 404 if there is no such conversation
        job, _ = svc.jobs.enqueue("memory.learn", {"conversation_id": body.conversation_id},
                                  dedupe_key=f"learn:{body.conversation_id}")
        return json_response(202, _job(job))

    @router.post("/memories/tidy", status_code=202, tags=["memory"],
                 summary="Merge duplicates, settle conflicts, expire old facts, flag what documents contradict")
    def tidy(request: Request):
        job, _ = services(request).jobs.enqueue("memory.tidy", {}, dedupe_key="memory.tidy")
        return json_response(202, _job(job))

    @router.get("/memories/{memory_id}/why", tags=["memory"], summary="Why do you believe this?")
    def why(request: Request, memory_id: str):
        return json_response(200, services(request).memories.why(memory_id))

    @router.post("/memories/{memory_id}/confirm", tags=["memory"], summary="Yes, this is right (confidence 100%)")
    def confirm(request: Request, memory_id: str, if_match: str | None = Header(default=None)):
        memory = services(request).memories.confirm(memory_id, parse_if_match(if_match))
        return json_response(200, memory, {"ETag": etag(memory["version"])})

    @router.patch("/memories/{memory_id}", tags=["memory"], summary="Correct a fact (needs If-Match)")
    def correct(request: Request, memory_id: str, body: MemoryChange, if_match: str | None = Header(default=None)):
        changes = body.model_dump(exclude_unset=True)
        if "valid_until" in changes and changes["valid_until"] is not None:
            from datetime import datetime, time, timezone

            changes["valid_until"] = datetime.combine(changes["valid_until"], time(23, 59), tzinfo=timezone.utc)
        memory = services(request).memories.correct(memory_id, changes, parse_if_match(if_match))
        return json_response(200, memory, {"ETag": etag(memory["version"])})

    return router
