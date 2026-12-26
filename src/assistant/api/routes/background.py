"""M4 routes, under /api/v2 only (v1 is deprecated and frozen: new features go to the current version).

    jobs           GET /jobs, GET /jobs/{id} (with every attempt), POST /jobs/{id}/cancel, /retry,
                   GET /jobs/kinds (the missed-work table), POST /jobs/kinds/{kind}/pause, /resume
    activity       GET /activity - the starting picture for one screen that shows everything
    feed           GET /feed (Server-Sent Events) - then live updates about everything
    reminders      POST/GET /reminders, PATCH /reminders/{id} (UI M4), GET/DELETE /schedules/{id}, GET /schedules
    briefing       PUT/GET/DELETE /briefing/schedule, GET /briefing, GET /briefing/stream (SSE)
    notifications  GET /notifications, POST /notifications/{id}/read
    uploads        POST /uploads, PUT /uploads/{id} (Content-Range), GET, DELETE (cancel)
    imports        POST /imports/calendar - a long import as a cancellable job
"""

import re
from datetime import date

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from assistant.api import streams
from assistant.api.http import idempotent, json_response
from assistant.api.routes.records import IDEMPOTENCY_KEY
from assistant.api.schemas import (
    BriefingScheduleSet, CalendarImportStart, JobKindRead, JobRead, NotificationRead, Page, ReminderChange, ReminderCreate,
    ScheduleRead, UploadRead, UploadStart,
)
from assistant.api.security import require_token
from assistant.services.errors import InvalidInput, NotFound
from assistant.services.schedules import BRIEFING_ID
from assistant.storage import NotFoundError

CONTENT_RANGE = re.compile(r"^bytes (\d+)-(\d+)/(\d+)$")
SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def services(request: Request):
    return request.app.state.services


def _page(items: list, total: int, limit: int, offset: int) -> dict:
    return {"items": items, "count": len(items), "limit": limit, "offset": offset,
            "next_offset": offset + limit if offset + len(items) < total else None}


def _job(job: dict) -> dict:
    return JobRead.model_validate(job).model_dump(mode="json")


def build_background_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    # ---------------- jobs ----------------
    @router.get("/jobs", response_model=Page[JobRead], tags=["jobs"], summary="Background jobs, newest first")
    def list_jobs(request: Request, status: str | None = None, kind: str | None = None,
                  limit: int = Query(default=50, ge=1, le=500), offset: int = Query(default=0, ge=0)):
        items, total = services(request).store.jobs.list_items(status, kind, limit, offset)
        return json_response(200, _page([_job(j) for j in items], total, limit, offset))

    @router.get("/jobs/kinds", response_model=list[JobKindRead], tags=["jobs"],
                summary="Every kind of job: priority, limits, and what happens to work missed while off")
    def job_kinds(request: Request):
        return json_response(200, services(request).jobs.describe_kinds())

    @router.post("/jobs/kinds/{kind}/pause", response_model=list[JobKindRead], tags=["jobs"],
                 summary="Hold back a kind of job (running ones finish; kept after a restart)")
    def pause_kind(request: Request, kind: str):
        services(request).jobs.pause(kind)
        return json_response(200, services(request).jobs.describe_kinds())

    @router.post("/jobs/kinds/{kind}/resume", response_model=list[JobKindRead], tags=["jobs"],
                 summary="Let a paused kind of job run again")
    def resume_kind(request: Request, kind: str):
        services(request).jobs.resume(kind)
        return json_response(200, services(request).jobs.describe_kinds())

    @router.get("/jobs/{job_id}", response_model=JobRead, tags=["jobs"],
                summary="One job, with every attempt and its error (why it failed, waits or was dropped)")
    def get_job(request: Request, job_id: int):
        return json_response(200, _job(services(request).jobs.get(job_id)))

    @router.post("/jobs/{job_id}/cancel", response_model=JobRead, tags=["jobs"],
                 summary="Cancel: a waiting job at once; a running one stops at its next step (202)")
    def cancel_job(request: Request, job_id: int):
        job = services(request).jobs.cancel(job_id)
        return json_response(202 if job["status"] == "running" else 200, _job(job))

    @router.post("/jobs/{job_id}/retry", response_model=JobRead, tags=["jobs"],
                 summary="Try a dead, cancelled or dropped job again (an import resumes where it stopped)")
    def retry_job(request: Request, job_id: int):
        return json_response(200, _job(services(request).jobs.retry(job_id)))

    # ---------------- one screen: what everything is doing ----------------
    @router.get("/activity", tags=["activity"],
                summary="Everything going on right now; then follow GET /feed?after=<seq> for changes")
    def activity(request: Request):
        svc = services(request)
        seq = svc.hub.last_seq                         # read FIRST: the feed from here misses nothing
        now = svc.clock.now()
        running, _ = svc.store.jobs.list_items("running", limit=50)
        queued, _ = svc.store.jobs.list_items("queued", limit=200)
        dead, _ = svc.store.jobs.list_items("dead", limit=20)
        queued.sort(key=lambda j: (j["run_at"] > now, j["priority"], j["run_at"], j["id"]))
        unread, unread_count = svc.store.notifications.list_items(unread_only=True, limit=10)
        return json_response(200, {
            "seq": seq, "now": now,
            "workers": {"limit": svc.jobs.pool.limit(), "busy_here": len(svc.jobs.pool.running)},
            "jobs": {"counts": svc.store.jobs.counts(now), "running": [_job(j) for j in running],
                     "next": [_job(j) for j in queued[:20]], "failing": [_job(j) for j in dead]},
            "paused_kinds": sorted(svc.store.jobs.paused_kinds()),
            "schedules": [ScheduleRead.model_validate(s).model_dump(mode="json") for s in svc.schedules.upcoming()],
            "uploads": [UploadRead.model_validate(u).model_dump(mode="json")
                        for u in svc.uploads.list_items(active_only=True)],
            "notifications": {"unread": unread_count,
                              "latest": [NotificationRead.model_validate(n).model_dump(mode="json") for n in unread]},
            "feed": {"subscribers": svc.hub.subscriber_count},
        })

    @router.get("/feed", tags=["activity"], summary="Live updates about everything (Server-Sent Events)",
                response_class=StreamingResponse)
    async def feed(request: Request, topics: list[str] | None = Query(default=None,
                   description="job, upload, reminder, briefing, schedule, notification, queue (default: all)"),
                   after: int | None = Query(default=None, ge=0, description="the last seq you saw"),
                   last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
                   max_events: int | None = Query(default=None, ge=1, le=100_000,
                                                  description="end after this many (scripts, tests)"),
                   heartbeat: float = Query(default=15.0, ge=0.05, le=300)):
        if after is None and last_event_id and last_event_id.isdigit():
            after = int(last_event_id)                 # the browser reconnects with this header
        events = streams.feed_events(request, services(request).hub, topics, after, max_events, heartbeat)
        return StreamingResponse(events, media_type="text/event-stream", headers=SSE_HEADERS)

    # ---------------- reminders and other schedules ----------------
    def schedule_read(schedule: dict) -> dict:
        return ScheduleRead.model_validate(schedule).model_dump(mode="json")

    @router.post("/reminders", status_code=201, response_model=ScheduleRead, tags=["reminders"],
                 summary="A one-off or repeating reminder ('at' a time, or 'when' in words)")
    def add_reminder(request: Request, body: ReminderCreate, idempotency_key: str | None = IDEMPOTENCY_KEY):
        def action():
            schedule = services(request).schedules.add_reminder(
                body.title, at=body.at, when=body.when, repeat=body.repeat, timezone=body.timezone,
                floating=body.floating, note=body.note)
            return 201, schedule_read(schedule), {"Location": f"/api/v2/schedules/{schedule['id']}"}
        return idempotent(request, body.model_dump(mode="json"), action)

    @router.patch("/reminders/{schedule_id}", response_model=ScheduleRead, tags=["reminders"],
                  summary="Edit a reminder: only the fields sent change (UI M4)")
    def change_reminder(request: Request, schedule_id: str, body: ReminderChange):
        changes = {k: getattr(body, k) for k in body.model_fields_set}
        if not changes:
            raise InvalidInput("send at least one field to change")
        return json_response(200, schedule_read(services(request).schedules.update_reminder(schedule_id, changes)))

    @router.get("/reminders", response_model=list[ScheduleRead], tags=["reminders"], summary="Your reminders")
    def list_reminders(request: Request):
        return json_response(200, [schedule_read(s) for s in services(request).schedules.list_items("reminder")])

    @router.get("/schedules", response_model=list[ScheduleRead], tags=["reminders"],
                summary="Everything scheduled: reminders, the daily briefing, nightly clean-up")
    def list_schedules(request: Request):
        return json_response(200, [schedule_read(s) for s in services(request).schedules.list_items()])

    @router.get("/schedules/{schedule_id}", response_model=ScheduleRead, tags=["reminders"], summary="One schedule")
    def get_schedule(request: Request, schedule_id: str):
        return json_response(200, schedule_read(services(request).schedules.get(schedule_id)))

    @router.delete("/schedules/{schedule_id}", status_code=204, tags=["reminders"],
                   summary="Delete a reminder or schedule (its past notifications stay)")
    def delete_schedule(request: Request, schedule_id: str):
        services(request).schedules.delete(schedule_id)
        return Response(status_code=204)

    # ---------------- the daily briefing ----------------
    @router.put("/briefing/schedule", response_model=ScheduleRead, tags=["briefing"],
                summary="Have a briefing waiting every morning (floating unless you give a timezone)")
    def set_briefing(request: Request, body: BriefingScheduleSet):
        return json_response(200, schedule_read(services(request).schedules.set_briefing(body.time, body.timezone)))

    @router.get("/briefing/schedule", response_model=ScheduleRead, tags=["briefing"], summary="When the briefing comes")
    def get_briefing_schedule(request: Request):
        return json_response(200, schedule_read(services(request).schedules.get(BRIEFING_ID)))

    @router.delete("/briefing/schedule", status_code=204, tags=["briefing"], summary="No more daily briefing")
    def delete_briefing_schedule(request: Request):
        services(request).schedules.delete(BRIEFING_ID)
        return Response(status_code=204)

    @router.get("/briefing", tags=["briefing"], summary="The briefing for today (or ?date=), written now")
    def get_briefing(request: Request, day: date | None = Query(default=None, alias="date")):
        svc = services(request)
        return json_response(200, svc.briefing.compose(svc.clock.now(), day=day))

    @router.get("/briefing/stream", tags=["briefing"], response_class=StreamingResponse,
                summary="The briefing sent word by word (Server-Sent Events); close the connection to stop it")
    async def stream_briefing(request: Request, day: date | None = Query(default=None, alias="date"),
                              pace_ms: int = Query(default=40, ge=0, le=1000)):
        params = {"pace_ms": pace_ms, "date": day.isoformat() if day else None}
        events = streams.answer_events(request, services(request), "briefing", params)
        return StreamingResponse(events, media_type="text/event-stream", headers=SSE_HEADERS)

    # ---------------- notifications ----------------
    @router.get("/notifications", response_model=Page[NotificationRead], tags=["notifications"],
                summary="Reminders, briefings, refused files, failing work - newest first")
    def list_notifications(request: Request, unread: bool = False, kind: str | None = None,
                           limit: int = Query(default=50, ge=1, le=500), offset: int = Query(default=0, ge=0)):
        items, total = services(request).store.notifications.list_items(unread, kind, None, limit, offset)
        return json_response(200, _page([NotificationRead.model_validate(n).model_dump(mode="json") for n in items],
                                        total, limit, offset))

    @router.post("/notifications/{notification_id}/read", response_model=NotificationRead, tags=["notifications"],
                 summary="Mark as seen")
    def read_notification(request: Request, notification_id: int):
        svc = services(request)
        try:
            note = svc.store.notifications.mark_read(notification_id, svc.clock.now())
        except NotFoundError as exc:
            raise NotFound(str(exc)) from None
        return json_response(200, NotificationRead.model_validate(note).model_dump(mode="json"))

    # ---------------- uploads ----------------
    def upload_read(upload: dict) -> dict:
        return UploadRead.model_validate(upload).model_dump(mode="json")

    @router.post("/uploads", status_code=201, response_model=UploadRead, tags=["uploads"],
                 summary="Start an upload (type, size and destination are checked now)")
    def start_upload(request: Request, body: UploadStart, idempotency_key: str | None = IDEMPOTENCY_KEY):
        def action():
            upload = services(request).uploads.start(body.filename, body.size, body.workspace, body.folder,
                                                     body.sha256, body.action)
            return 201, upload_read(upload), {"Location": f"/api/v2/uploads/{upload['id']}"}
        return idempotent(request, body.model_dump(mode="json"), action)

    @router.get("/uploads", response_model=list[UploadRead], tags=["uploads"], summary="Recent uploads")
    def list_uploads(request: Request, active: bool = False, limit: int = Query(default=50, ge=1, le=500)):
        return json_response(200, [upload_read(u) for u in services(request).uploads.list_items(active, limit)])

    @router.get("/uploads/{upload_id}", response_model=UploadRead, tags=["uploads"],
                summary="How far an upload got (resume from next_offset), or what the check decided")
    def get_upload(request: Request, upload_id: str):
        return json_response(200, upload_read(services(request).uploads.get(upload_id)))

    @router.put("/uploads/{upload_id}", response_model=UploadRead, tags=["uploads"],
                summary="Send one piece. Header Content-Range: bytes <first>-<last>/<total>")
    async def put_piece(request: Request, upload_id: str,
                        content_range: str = Header(alias="Content-Range",
                                                    description="e.g. bytes 0-1048575/5000000")):
        match = CONTENT_RANGE.match(content_range.strip())
        if not match:
            raise InvalidInput("Content-Range must look like 'bytes 0-1048575/5000000'")
        first, last, total = (int(g) for g in match.groups())
        if last < first or last >= total:
            raise InvalidInput("Content-Range: first <= last < total")
        data = await request.body()                    # at most max_request_kb: the size limit applies
        upload = await run_in_threadpool(services(request).uploads.receive, upload_id, first, last, total, data)
        return json_response(200, upload_read(upload))

    @router.delete("/uploads/{upload_id}", response_model=UploadRead, tags=["uploads"],
                   summary="Cancel an upload (its data is deleted)")
    def cancel_upload(request: Request, upload_id: str):
        return json_response(200, upload_read(services(request).uploads.cancel(upload_id)))

    # ---------------- long imports ----------------
    @router.post("/imports/calendar", status_code=202, response_model=JobRead, tags=["jobs"],
                 summary="Import a .ics file from a workspace in the background (cancel / retry via /jobs)")
    def import_calendar(request: Request, body: CalendarImportStart, idempotency_key: str | None = IDEMPOTENCY_KEY):
        svc = services(request)
        if not body.path.lower().endswith(".ics"):
            raise InvalidInput("path must be a .ics file")
        svc.boundary.resolve(body.workspace, body.path)            # refuse at once if it is not there

        def action():
            job, created = svc.jobs.enqueue("import.calendar", body.model_dump(),
                                            dedupe_key=f"import:{body.workspace}:{body.path}")
            return 202, _job(job), {"Location": f"/api/v2/jobs/{job['id']}"}
        return idempotent(request, body.model_dump(mode="json"), action)

    return router

