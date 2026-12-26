"""All routes of one API version. /api/v1 and /api/v2 are built from this same function, so the
service rules are identical; only the shape of some answers differs (see api/versions.py)."""

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import AwareDatetime

from assistant.api.http import etag, idempotent, json_response, parse_if_match
from assistant.api.routes.records import IDEMPOTENCY_KEY, IF_MATCH, add_record_routes
from assistant.api.schemas import (
    EventCreate, EventRead, EventSaved, EventSplit, EventSplitResult, EventUpdate, FileContent, FileEntry, FileWrite, FileWritten,
    HookDeliveryRead, HookInfo, IcsImport, ImportReport, NoteCreate, NoteRead, NoteUpdate, Occurrence,
    OccurrenceMove, Clash, ParsedTime, SearchHit, TaskCreate, TaskRead, TaskUpdate, WorkspaceInfo,
)
from assistant.api.security import require_token
from assistant.services.errors import InvalidInput
from assistant.timephrases import parse_phrase
from assistant.domain import utc_now


def services(request: Request):
    return request.app.state.services


def settings(request: Request):
    return request.app.state.settings_provider()


def build_router(version: int) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    # ---------------- tasks ----------------
    add_record_routes(router, version, path="/tasks", service="tasks", tag="tasks",
                      Create=TaskCreate, Update=TaskUpdate, Read=TaskRead)

    def task_action(name):
        def action(request: Request, task_id: str, if_match: str | None = IF_MATCH,
                   idempotency_key: str | None = IDEMPOTENCY_KEY):
            def run():
                record = getattr(services(request).tasks, name)(task_id, parse_if_match(if_match))
                return 200, TaskRead.model_validate(record).model_dump(mode="json"), {"ETag": etag(record["version"])}
            return idempotent(request, {"task": task_id, "action": name}, run)
        action.__name__ = f"{name}_task"
        return action

    router.add_api_route("/tasks/{task_id}/complete", task_action("complete"), methods=["POST"],
                         response_model=TaskRead, tags=["tasks"], summary="Mark done (tells hooks: task.completed)")
    router.add_api_route("/tasks/{task_id}/reopen", task_action("reopen"), methods=["POST"],
                         response_model=TaskRead, tags=["tasks"], summary="Mark not done (tells hooks: task.reopened)")

    @router.get("/projects", tags=["tasks"], summary="Projects, for naming and filtering tasks (read-only)")
    def list_projects(request: Request):
        rows = services(request).store.projects.list_items(limit=500)
        return json_response(200, sorted(({"id": r["id"], "name": r["name"]} for r in rows),
                                         key=lambda p: p["name"].lower()))

    # ---------------- notes ----------------
    @router.get("/notes/search", response_model=list[SearchHit], tags=["notes"], summary="Search notes")
    def search_notes(request: Request, q: str = Query(min_length=1), limit: int = Query(default=20, ge=1, le=100)):
        return json_response(200, services(request).notes.search(q, limit))

    add_record_routes(router, version, path="/notes", service="notes", tag="notes",
                      Create=NoteCreate, Update=NoteUpdate, Read=NoteRead)

    # ---------------- events ----------------
    def default_timezone(request, values):
        values["timezone"] = values.get("timezone") or settings(request).timezone
        return values

    def clash_hints(request, record):
        return {"clashes": services(request).calendar.clashes_for(record)}

    @router.get("/events/occurrences", response_model=list[Occurrence], tags=["events"],
                summary="Every event happening in a time window, repeating ones expanded")
    def list_occurrences(request: Request, start: AwareDatetime, end: AwareDatetime, event_id: str | None = None):
        return json_response(200, services(request).calendar.occurrences(start, end, event_id))

    @router.get("/events/clashes", response_model=list[Clash], tags=["events"],
                summary="Events whose real (UTC) times overlap in a window")
    def list_clashes(request: Request, start: AwareDatetime, end: AwareDatetime):
        return json_response(200, services(request).calendar.clashes(start, end))

    @router.post("/events/import-ics", response_model=ImportReport, tags=["events"],
                 summary="Import another calendar tool's .ics export (safe to repeat)")
    def import_ics(request: Request, body: IcsImport, idempotency_key: str | None = IDEMPOTENCY_KEY):
        return idempotent(request, body.model_dump(), lambda: (200, services(request).calendar.import_ics(body.ics), None))

    add_record_routes(router, version, path="/events", service="calendar", tag="events",
                      Create=EventCreate, Update=EventUpdate, Read=EventRead, Saved=EventSaved,
                      before_create=default_timezone, after_write=clash_hints)

    def saved_event(request, record):
        body = EventSaved.model_validate({**record, **clash_hints(request, record)}).model_dump(mode="json")
        return json_response(200, body, {"ETag": etag(record["version"])})

    @router.put("/events/{event_id}/occurrences/{occurrence}", response_model=EventSaved, tags=["events"],
                summary="Move ONE occurrence of a repeating event (e.g. this week only)")
    def move_occurrence(request: Request, event_id: str, occurrence: str, body: OccurrenceMove,
                        if_match: str | None = IF_MATCH):
        record = services(request).calendar.move_occurrence(event_id, occurrence, body.start_at, body.end_at,
                                                            parse_if_match(if_match))
        return saved_event(request, record)

    @router.delete("/events/{event_id}/occurrences/{occurrence}", response_model=EventSaved, tags=["events"],
                   summary="Cancel ONE occurrence of a repeating event")
    def cancel_occurrence(request: Request, event_id: str, occurrence: str, if_match: str | None = IF_MATCH):
        record = services(request).calendar.cancel_occurrence(event_id, occurrence, parse_if_match(if_match))
        return saved_event(request, record)

    @router.post("/events/{event_id}/occurrences/{occurrence}/restore", response_model=EventSaved,
                 tags=["events"], summary="Undo a move or cancel of one occurrence")
    def restore_occurrence(request: Request, event_id: str, occurrence: str, if_match: str | None = IF_MATCH):
        record = services(request).calendar.restore_occurrence(event_id, occurrence, parse_if_match(if_match))
        return saved_event(request, record)

    @router.post("/events/{event_id}/split", response_model=EventSplitResult, tags=["events"],
                 summary="Change 'this and following' events of a series (ends the old series, starts a new one)")
    def split_event(request: Request, event_id: str, body: EventSplit, if_match: str | None = IF_MATCH,
                    idempotency_key: str | None = IDEMPOTENCY_KEY):
        def run():
            result = services(request).calendar.split_series(event_id, body.occurrence, body.changes.changes(),
                                                             parse_if_match(if_match))
            series = {**result["series"], **clash_hints(request, result["series"])}
            content = EventSplitResult.model_validate({**result, "series": series}).model_dump(mode="json")
            return 200, content, None
        return idempotent(request, {"event_id": event_id, "if_match": if_match,
                                    **body.model_dump(mode="json")}, run)

    # ---------------- files (inside workspaces only) ----------------
    @router.get("/files", response_model=list[WorkspaceInfo], tags=["files"], summary="Your workspaces")
    def list_workspaces(request: Request):
        return json_response(200, services(request).files.workspaces())

    @router.get("/files/{workspace}", response_model=list[FileEntry], tags=["files"],
                summary="List a folder inside a workspace")
    def list_folder(request: Request, workspace: str, path: str = ""):
        return json_response(200, services(request).files.list_folder(workspace, path))

    @router.get("/files/{workspace}/content", response_model=FileContent, tags=["files"],
                summary="Read a text file inside a workspace")
    def read_file(request: Request, workspace: str, path: str):
        result = services(request).files.read(workspace, path)
        return json_response(200, result, {"ETag": result["etag"]})

    @router.put("/files/{workspace}/content", response_model=FileWritten, tags=["files"],
                summary="Create or replace a text file inside a workspace")
    def write_file(request: Request, workspace: str, path: str, body: FileWrite,
                   if_match: str | None = Header(default=None, alias="If-Match",
                                                 description="ETag you read; needed to replace an existing file"),
                   if_none_match: str | None = Header(default=None, alias="If-None-Match",
                                                      description='"*" = only create, never replace'),
                   idempotency_key: str | None = IDEMPOTENCY_KEY):
        def run():
            result = services(request).files.write(workspace, path, body.content, if_match=if_match,
                                                   create_only=(if_none_match or "").strip() == "*")
            return 200, result, {"ETag": result["etag"]}
        return idempotent(request, {"workspace": workspace, "path": path, **body.model_dump()}, run)

    # ---------------- search, date phrases, hooks ----------------
    @router.get("/search", response_model=list[SearchHit], tags=["search"],
                summary="Full-text search across notes, tasks and messages")
    def search(request: Request, q: str = Query(min_length=1),
               kinds: list[str] | None = Query(default=None, description="note, task, message"),
               limit: int = Query(default=20, ge=1, le=100)):
        return json_response(200, services(request).search(q, kinds=kinds, limit=limit))

    @router.get("/time/parse", response_model=ParsedTime, tags=["time"],
                summary="Turn a phrase like 'next Friday at 3pm' into a time (or say it is not understood)")
    def parse_time(request: Request, text: str = Query(min_length=1, max_length=200),
                   reference: AwareDatetime | None = None, timezone: str | None = None):
        zone = timezone or settings(request).timezone
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            raise InvalidInput(f"unknown time zone {zone!r}") from None
        result = parse_phrase(text, reference or utc_now(), zone)
        if result is None:
            return json_response(200, {"text": text, "understood": False, "at": None, "all_day": None})
        return json_response(200, {"text": text, "understood": True, **result})

    @router.get("/hooks", response_model=list[HookInfo], tags=["hooks"], summary="Configured hooks (from config.toml)")
    def list_hooks(request: Request):
        return json_response(200, services(request).hooks.describe())

    @router.get("/hooks/deliveries", response_model=list[HookDeliveryRead], tags=["hooks"],
                summary="What each local script has been told, newest first")
    def list_deliveries(request: Request, hook: str | None = None, limit: int = Query(default=50, ge=1, le=500)):
        return json_response(200, services(request).store.hook_log.recent(hook, limit))

    return router
