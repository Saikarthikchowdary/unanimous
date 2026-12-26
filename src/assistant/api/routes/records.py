"""Routes every record kind (tasks, notes, events) has: list, create, read, change, delete,
undelete, history, restore. Each route only translates HTTP <-> service call; the rules are
in assistant/services."""

from typing import Literal

from fastapi import APIRouter, Header, Query, Request
from pydantic import AwareDatetime
from sqlalchemy import text

from assistant.api.errors import ApiError
from assistant.api.http import etag, idempotent, json_response, parse_if_match
from assistant.api.schemas import HistoryEntry, Page

IF_MATCH = Header(default=None, alias="If-Match", description='The ETag you read, e.g. "3" ("*" = overwrite)')
IDEMPOTENCY_KEY = Header(default=None, alias="Idempotency-Key",
                         description="Any unique text; a retry with the same key is not carried out twice")


def add_record_routes(router: APIRouter, version: int, *, path: str, service: str, tag: str,
                      Create, Update, Read, Saved=None, before_create=None, after_write=None):
    """path: '/tasks'. service: attribute of Services, e.g. 'tasks'. Saved: answer for writes
    (defaults to Read). before_create(request, values) and after_write(request, record) -> extra fields."""
    Saved = Saved or Read

    def svc(request: Request):
        return getattr(request.app.state.services, service)

    def read(record: dict) -> dict:
        return Read.model_validate(record).model_dump(mode="json")

    def saved(request: Request, record: dict) -> dict:
        extra = after_write(request, record) if after_write else {}
        return Saved.model_validate({**record, **extra}).model_dump(mode="json")

    list_model = Page[Read] if version >= 2 else list[Read]

    browsable = service in ("tasks", "notes")
    only = {"tasks": {"priority", "due_before", "due_after", "status"}, "notes": {"tag", "pinned"}}.get(service, {"status"})

    @router.get(path, response_model=list_model, tags=[tag], summary=f"List {tag}")
    def list_records(request: Request, project_id: str | None = None,
                     status: str | None = Query(default=None, description="tasks only: todo, in_progress, done, cancelled; several with commas, e.g. todo,in_progress"),
                     trash: bool = Query(default=False, description="true = list what is in the trash"),
                     q: str | None = Query(default=None, max_length=200,
                                           description="tasks/notes: words that must all appear in the title or text"),
                     sort: str = Query(default="updated", description="tasks: updated, created, title, due, priority, "
                                       "status. notes: updated, created, title"),
                     order: Literal["asc", "desc"] | None = Query(default=None, description="default: the natural order"),
                     priority: str | None = Query(default=None, description="tasks only: low, normal, high, urgent"),
                     due_before: AwareDatetime | None = Query(default=None, description="tasks only"),
                     due_after: AwareDatetime | None = Query(default=None, description="tasks only"),
                     tag: str | None = Query(default=None, max_length=100, description="notes only"),
                     pinned: bool | None = Query(default=None, description="notes only"),
                     limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)):
        given = {name for name, value in {"status": status, "priority": priority, "due_before": due_before,
                                          "due_after": due_after, "tag": tag, "pinned": pinned}.items()
                 if value is not None}
        wrong = sorted(given - only)
        if wrong or (not browsable and (q or sort != "updated" or order)):
            names = wrong or ["q/sort/order"]
            raise ApiError(422, "validation_error", f"{tag} cannot be filtered by {', '.join(names)}",
                           problems=[{"field": name, "problem": f"not available for {tag}"} for name in names])
        several = version >= 2 and browsable and status is not None and "," in status
        filters = {k: v for k, v in {"project_id": project_id, "status": None if several else status,
                                     "priority": priority, "pinned": pinned}.items() if v is not None}
        if version >= 2 and browsable:
            repo_model = svc(request).repo.model
            where = []
            if several:              # e.g. "todo,in_progress" = the open tasks
                where.append(repo_model.status.in_([part.strip() for part in status.split(",") if part.strip()]))
            if due_before is not None:
                where.append(repo_model.due_at < due_before)
            if due_after is not None:
                where.append(repo_model.due_at >= due_after)
            if tag is not None:
                where.append(text("EXISTS (SELECT 1 FROM json_each(notes.tags) WHERE json_each.value = :tag)")
                             .bindparams(tag=tag))
            records, total = svc(request).browse(deleted=trash, q=q, sort=sort, limit=limit, offset=offset,
                                                 descending=None if order is None else order == "desc",
                                                 where=where, **filters)
            items = [read(r) for r in records]
            more = offset + len(items) < total
            return json_response(200, {"items": items, "count": len(items), "limit": limit, "offset": offset,
                                       "next_offset": offset + limit if more else None, "total": total})
        records = svc(request).list_items(limit=limit + 1, offset=offset, deleted=trash, **filters)
        more = len(records) > limit
        items = [read(r) for r in records[:limit]]
        if version >= 2:
            return json_response(200, {"items": items, "count": len(items), "limit": limit, "offset": offset,
                                       "next_offset": offset + limit if more else None})
        return json_response(200, items)

    @router.post(path, status_code=201, response_model=Saved, tags=[tag], summary=f"Create {tag[:-1]}")
    def create_record(request: Request, body: Create, idempotency_key: str | None = IDEMPOTENCY_KEY):
        def action():
            values = body.model_dump(mode="python")
            if before_create:
                values = before_create(request, values)
            record = svc(request).create(values)
            return 201, saved(request, record), {"ETag": etag(record["version"]),
                                                 "Location": f"{request.url.path}/{record['id']}"}
        return idempotent(request, body.model_dump(mode="json"), action)

    @router.get(path + "/{record_id}", response_model=Read, tags=[tag], summary=f"Read one {tag[:-1]}")
    def get_record(request: Request, record_id: str):
        record = svc(request).get(record_id)
        return json_response(200, read(record), {"ETag": etag(record["version"])})

    @router.patch(path + "/{record_id}", response_model=Saved, tags=[tag], summary=f"Change some fields")
    def update_record(request: Request, record_id: str, body: Update, if_match: str | None = IF_MATCH,
                      idempotency_key: str | None = IDEMPOTENCY_KEY):
        def action():
            record = svc(request).update(record_id, body.changes(), parse_if_match(if_match))
            return 200, saved(request, record), {"ETag": etag(record["version"])}
        return idempotent(request, body.model_dump(mode="json", exclude_unset=True), action)

    @router.delete(path + "/{record_id}", response_model=Read, tags=[tag], summary="Move to the trash")
    def delete_record(request: Request, record_id: str, if_match: str | None = IF_MATCH):
        record = svc(request).delete(record_id, parse_if_match(if_match))
        return json_response(200, read(record), {"ETag": etag(record["version"])})

    @router.post(path + "/{record_id}/undelete", response_model=Read, tags=[tag], summary="Bring back from the trash")
    def undelete_record(request: Request, record_id: str):
        record = svc(request).undelete(record_id)
        return json_response(200, read(record), {"ETag": etag(record["version"])})

    @router.get(path + "/{record_id}/history", response_model=list[HistoryEntry], tags=[tag],
                summary="Every saved version, oldest first")
    def record_history(request: Request, record_id: str):
        return json_response(200, svc(request).history(record_id))

    @router.post(path + "/{record_id}/history/{version_number}/restore", response_model=Saved, tags=[tag],
                 summary="Make it look like an earlier version (saved as a new version)")
    def restore_record(request: Request, record_id: str, version_number: int, if_match: str | None = IF_MATCH):
        record = svc(request).restore_version(record_id, version_number, parse_if_match(if_match))
        return json_response(200, saved(request, record), {"ETag": etag(record["version"])})
