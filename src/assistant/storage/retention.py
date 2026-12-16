"""How long data is kept, in plain words (this text is also shown by `assistant retention rules`):

1. Finished or cancelled tasks go to the trash <retention_days> days after they were finished.
2. Conversations nobody has touched for <retention_days> days go to the trash, unless pinned.
3. Notes, events, projects, workflows and memories stay until YOU delete them.
4. Anything in the trash is deleted for good after <trash_days> days.
5. The change history of a record keeps the last <retention_days> days, but always at least
   its newest entry. History is deleted together with its record.
6. Run records (data/runs) older than <retention_days> days are removed.
7. Retry keys (Idempotency-Key) are forgotten after 24 hours; the record of what local scripts
   (hooks) were told is kept for <retention_days> days.
8. Background jobs that finished (done, failing, cancelled, skipped) are removed <retention_days>
   days after they finished, with their attempts. Waiting or running work is never removed.
9. Notifications you have read are removed after <retention_days> days. Unread ones stay until
   you have seen them.
10. One-off reminders that already fired are removed <retention_days> days later. Repeating
   reminders, the briefing and the clean-up stay until you delete them.
11. Uploads that never finished are deleted after upload_expiry_hours (24 by default). The record
   of finished uploads is kept <retention_days> days; the stored files are yours and stay.

Nothing goes straight from "in use" to "gone": rule 1 and 2 only move things to the trash,
so there is always a trash period in which they can be brought back.
"""

import shutil
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import and_, delete, func, select

from assistant import observability
from assistant.storage.errors import NotFoundError
from assistant.storage.models import Conversation, RecordHistory, Task

EXPIRING_SOON_DAYS = 7


def describe_rules(retention_days: int, trash_days: int) -> str:
    return (__doc__.replace("<retention_days>", str(retention_days))
            .replace("<trash_days>", str(trash_days)).strip())


def _finished_tasks_before(cutoff):
    finished = func.coalesce(Task.completed_at, Task.updated_at)
    return select(Task).where(Task.deleted_at.is_(None), Task.status.in_(["done", "cancelled"]), finished < cutoff)


def _idle_conversations_before(cutoff):
    return select(Conversation).where(
        Conversation.deleted_at.is_(None), Conversation.pinned.is_(False), Conversation.last_activity_at < cutoff)


def _short(kind, row) -> dict:
    return {"kind": kind, "id": row.id, "title": getattr(row, "title", None) or getattr(row, "name", "")}


def preview(store, now: datetime, retention_days: int, trash_days: int) -> dict:
    """What apply() would do right now, and what will start expiring within a week. Changes nothing."""
    keep_cutoff = now - timedelta(days=retention_days)
    soon_cutoff = keep_cutoff + timedelta(days=EXPIRING_SOON_DAYS)
    trash_cutoff = now - timedelta(days=trash_days)
    with store.db.session() as session:
        to_trash = ([_short("task", t) for t in session.scalars(_finished_tasks_before(keep_cutoff))] +
                    [_short("conversation", c) for c in session.scalars(_idle_conversations_before(keep_cutoff))])
        trash_ids = {item["id"] for item in to_trash}
        expiring_soon = [
            item for item in
            [_short("task", t) for t in session.scalars(_finished_tasks_before(soon_cutoff))] +
            [_short("conversation", c) for c in session.scalars(_idle_conversations_before(soon_cutoff))]
            if item["id"] not in trash_ids
        ]
        to_purge = []
        for repo in store.repositories.values():
            model = repo.model
            for row in session.scalars(select(model).where(model.deleted_at < trash_cutoff)):
                to_purge.append(_short(repo.kind, row))
    return {"to_trash": to_trash, "to_purge": to_purge, "expiring_soon": expiring_soon}


def _prune_history(session, cutoff) -> int:
    newest = (select(RecordHistory.entity_type, RecordHistory.entity_id,
                     func.max(RecordHistory.version).label("v"))
              .group_by(RecordHistory.entity_type, RecordHistory.entity_id).subquery())
    keep_newest = select(RecordHistory.id).join(newest, and_(
        RecordHistory.entity_type == newest.c.entity_type,
        RecordHistory.entity_id == newest.c.entity_id,
        RecordHistory.version == newest.c.v))
    result = session.execute(
        delete(RecordHistory).where(RecordHistory.changed_at < cutoff, RecordHistory.id.not_in(keep_newest)))
    return result.rowcount


def _prune_run_folders(runs_dir: Path, cutoff: datetime) -> int:
    removed = 0
    if not runs_dir.exists():
        return 0
    current = observability.get_recorder().run_dir.parent.name if observability.current_run_id() else None
    for day_folder in runs_dir.iterdir():
        if not day_folder.is_dir() or day_folder.name == current:
            continue
        try:
            day = datetime.strptime(day_folder.name, "%Y-%m-%d").date()
        except ValueError:
            continue                                   # not a run folder: never delete it
        if day < cutoff.date():
            shutil.rmtree(day_folder)
            removed += 1
    return removed


def apply(store, now: datetime, retention_days: int, trash_days: int, runs_dir: Path | None = None) -> dict:
    """Carry out the rules. Each record is moved/deleted in its own small transaction."""
    plan = preview(store, now, retention_days, trash_days)
    with observability.track("retention.apply") as extra:
        for item in plan["to_trash"]:
            store.repositories[item["kind"]].delete(item["id"], actor="retention")
        for item in plan["to_purge"]:
            try:
                store.repositories[item["kind"]].purge(item["id"], actor="retention")
            except NotFoundError:
                pass                                   # already removed together with its project
        with store.db.session() as session:
            history_removed = _prune_history(session, now - timedelta(days=retention_days))
        folders_removed = _prune_run_folders(runs_dir, now - timedelta(days=retention_days)) if runs_dir else 0
        keys_removed = store.idempotency.prune(now)
        keep_from = now - timedelta(days=retention_days)
        deliveries_removed = store.hook_log.prune(keep_from)
        counts = {"moved_to_trash": len(plan["to_trash"]), "purged": len(plan["to_purge"]),
                  "history_entries_removed": history_removed, "run_day_folders_removed": folders_removed,
                  "retry_keys_removed": keys_removed, "hook_deliveries_removed": deliveries_removed,
                  "jobs_removed": store.jobs.prune(keep_from),
                  "notifications_removed": store.notifications.prune(keep_from),
                  "reminders_removed": store.schedules.prune_finished(keep_from),
                  "upload_records_removed": store.uploads.prune(keep_from)}
        extra.update(counts)
    return counts
