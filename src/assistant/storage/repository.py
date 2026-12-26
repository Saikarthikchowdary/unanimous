"""The data-access layer: create, read, update, delete, history, restore, trash.

Callers pass and receive plain dictionaries. They never see SQLAlchemy sessions or rows,
so storage can change without the rest of the system noticing.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete as sql_delete
from sqlalchemy import case, func, or_, select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from assistant import observability
from assistant.domain import Priority, TaskStatus, clean_text, utc_now
from assistant.storage import search
from assistant.storage.db import Database
from assistant.storage.errors import ConflictError, DataValidationError, NotFoundError
from assistant.storage.models import (
    Conversation, Event, Memory, Message, Note, Project, RecordHistory, Task, UTCDateTime, Workflow,
)

SYSTEM_FIELDS = {"id", "version", "created_at", "updated_at", "deleted_at"}


def _json_value(value):
    """History snapshots are stored as JSON, so datetimes become ISO strings (always in UTC,
    so the same moment written in two time zones compares as equal)."""
    return value.astimezone(UTC).isoformat() if isinstance(value, datetime) else value


class Repository:
    """Generic repository for one kind of versioned record. Subclasses add the kind's rules."""

    kind = ""
    model = None
    editable: set[str] = set()
    required: set[str] = set()
    text_fields: set[str] = set()      # cleaned with clean_text()
    title_field: str | None = None     # must not be empty
    search_fields: tuple[str, str] | None = None   # (title, body) to put in the search index

    def __init__(self, db: Database):
        self.db = db
        columns = self.model.__table__.columns
        self.datetime_fields = {c.key for c in columns if isinstance(c.type, UTCDateTime)}

    # ---------- turning rows into dictionaries ----------

    def _to_dict(self, row) -> dict:
        return {c.key: getattr(row, c.key) for c in self.model.__table__.columns}

    def _snapshot(self, row) -> dict:
        return {k: _json_value(v) for k, v in self._to_dict(row).items()}

    # ---------- validation ----------

    def _clean(self, values: dict, creating: bool) -> dict:
        unknown = set(values) - self.editable
        if unknown:
            raise DataValidationError(f"{self.kind}: unknown or read-only field(s): {sorted(unknown)}")
        if creating:
            missing = self.required - set(values)
            if missing:
                raise DataValidationError(f"{self.kind}: missing required field(s): {sorted(missing)}")

        cleaned = {}
        for name, value in values.items():
            if name in self.text_fields and value is not None:
                if not isinstance(value, str):
                    raise DataValidationError(f"{self.kind}.{name} must be text")
                value = clean_text(value)
                if name == self.title_field:
                    value = value.strip()
                    if not value:
                        raise DataValidationError(f"{self.kind}.{name} must not be empty")
            if name in self.datetime_fields and value is not None:
                if isinstance(value, str):
                    try:
                        value = datetime.fromisoformat(value)
                    except ValueError:
                        raise DataValidationError(f"{self.kind}.{name}: not a date/time: {value!r}") from None
                if value.tzinfo is None:
                    raise DataValidationError(f"{self.kind}.{name} must include a time zone")
            cleaned[name] = value
        return cleaned

    def _check(self, row, changed: set[str]) -> None:
        """Rules about the whole record (e.g. an event ends after it starts). Override per kind."""

    # ---------- the pieces every write shares ----------

    def _get_row(self, session: Session, record_id: str, include_deleted: bool = False):
        row = session.get(self.model, record_id)
        if row is None or (row.deleted_at is not None and not include_deleted):
            raise NotFoundError(self.kind, record_id)
        return row

    def _write_history(self, session: Session, row, action: str, changed: set[str], actor: str) -> None:
        session.add(RecordHistory(
            entity_type=self.kind, entity_id=row.id, version=row.version, action=action,
            changed_fields=sorted(changed), snapshot=self._snapshot(row), actor=actor,
        ))

    def _reindex(self, session: Session, row) -> None:
        if self.search_fields:
            title_field, body_field = self.search_fields
            search.index_record(session, self.kind, row.id, getattr(row, title_field), getattr(row, body_field))

    def _unindex(self, session: Session, row) -> None:
        if self.search_fields:
            search.remove_record(session, self.kind, row.id)

    def _apply(self, session: Session, row, changes: dict, action: str, actor: str) -> dict:
        changed = {name for name, value in changes.items() if getattr(row, name) != value}
        if not changed:
            return self._to_dict(row)
        for name in changed:
            setattr(row, name, changes[name])
        self._check(row, changed)
        row.updated_at = utc_now()
        session.flush()                          # UPDATE ... WHERE version = <old>; bumps version
        self._write_history(session, row, action, changed, actor)
        self._reindex(session, row)
        return self._to_dict(row)

    # ---------- public operations ----------

    def create(self, values: dict, actor: str = "user", record_id: str | None = None) -> dict:
        """record_id: only for imports that need a stable id (e.g. seed data), so that
        importing the same file twice finds the existing record instead of duplicating it."""
        values = self._clean(values, creating=True)
        # Fill in simple column defaults now (e.g. status="todo") so _check sees real values.
        for column in self.model.__table__.columns:
            if column.key not in values and column.default is not None and column.default.is_scalar:
                values[column.key] = column.default.arg
        with observability.track("store.create", kind=self.kind, actor=actor) as extra:
            with self.db.session() as session:
                result = self._insert(session, values, record_id, actor)
            extra["record_id"] = result["id"]
        return result

    def _prepare_new(self, values: dict) -> dict:
        values = self._clean(values, creating=True)
        for column in self.model.__table__.columns:
            if column.key not in values and column.default is not None and column.default.is_scalar:
                values[column.key] = column.default.arg
        return values

    def _insert(self, session: Session, values: dict, record_id: str | None, actor: str) -> dict:
        row = self.model(**values)
        if record_id is not None:
            row.id = record_id
        self._check(row, set(values))
        session.add(row)
        session.flush()                          # assigns id and version 1
        self._write_history(session, row, "create", set(values), actor)
        self._reindex(session, row)
        return self._to_dict(row)

    def update_and_create(self, record_id: str, changes: dict, expected_version: int | None,
                          new_values: dict, new_id: str | None = None, actor: str = "user") -> tuple[dict, dict]:
        """Change one record and create another in ONE transaction: both happen or neither does.
        Used to split a repeating event ("this and following"). No merge here: if the record moved on
        since expected_version, nothing is written (ConflictError)."""
        changes = self._clean(changes, creating=False)
        new_values = self._prepare_new(new_values)
        try:
            with self.db.session() as session:
                row = self._get_row(session, record_id)
                if expected_version is not None and expected_version != row.version:
                    raise ConflictError(f"{self.kind} '{record_id}' changed since you read it "
                                        f"(now version {row.version})", current_version=row.version)
                updated = self._apply(session, row, changes, "update", actor)
                created = self._insert(session, new_values, new_id, actor)
                return updated, created
        except StaleDataError:
            raise ConflictError(f"{self.kind} '{record_id}' changed while saving; read it again and retry") from None

    def get(self, record_id: str, include_deleted: bool = False) -> dict:
        with self.db.session() as session:
            return self._to_dict(self._get_row(session, record_id, include_deleted))

    def list_items(self, *, deleted: bool = False, limit: int = 100, offset: int = 0, **filters) -> list[dict]:
        """deleted=False: normal items. deleted=True: only the trash. filters: e.g. project_id="..."."""
        unknown = set(filters) - {c.key for c in self.model.__table__.columns}
        if unknown:
            raise DataValidationError(f"{self.kind}: cannot filter on {sorted(unknown)}")
        query = select(self.model)
        query = query.where(self.model.deleted_at.is_not(None) if deleted else self.model.deleted_at.is_(None))
        for name, value in filters.items():
            query = query.where(getattr(self.model, name) == value)
        # The id breaks ties: Windows' clock often gives many saves the same time, and SQL does not
        # promise any order for ties - pages could otherwise repeat or skip records (gap G46).
        query = query.order_by(self.model.updated_at.desc(), self.model.id.desc()).limit(limit).offset(offset)
        with self.db.session() as session:
            return [self._to_dict(row) for row in session.scalars(query)]

    # What browse() may search, sort and filter on, per kind (the UI lists, gap U-B5).
    BROWSE = {
        "task": {"search": ("title", "notes"), "sort": ("updated", "created", "title", "due", "priority", "status")},
        "note": {"search": ("title", "body"), "sort": ("updated", "created", "title")},
    }
    _SORT_COLUMNS = {"updated": "updated_at", "created": "created_at", "title": "title", "due": "due_at"}
    _RANK = {"priority": [p.value for p in Priority][::-1], "status": [s.value for s in TaskStatus]}

    def browse(self, *, deleted: bool = False, q: str | None = None, sort: str = "updated",
               descending: bool | None = None, limit: int = 100, offset: int = 0,
               where: list | None = None, **filters) -> tuple[list[dict], int]:
        """One page of a filtered, searched and sorted list, plus how many match in total.

        q: words that must all appear (any case) in the kind's text fields. where: extra SQL conditions.
        descending=None: the natural order for the sort (newest first for dates, A-Z for titles,
        soonest due first, most urgent first). Ties are broken by id, so pages never repeat or skip."""
        spec = self.BROWSE.get(self.kind)
        if spec is None or sort not in spec["sort"]:
            raise DataValidationError(f"{self.kind}: cannot sort by {sort!r}")
        model = self.model
        conditions = [model.deleted_at.is_not(None) if deleted else model.deleted_at.is_(None)]
        for name, value in filters.items():
            conditions.append(getattr(model, name) == value)
        for word in (q or "").split()[:10]:
            pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            conditions.append(or_(*(getattr(model, f).ilike(pattern, escape="\\") for f in spec["search"])))
        conditions.extend(where or [])
        if descending is None:
            descending = sort in ("updated", "created")
        if sort in self._RANK:
            ranks = self._RANK[sort]
            key = case({value: index for index, value in enumerate(ranks)}, value=getattr(model, sort), else_=len(ranks))
        else:
            key = getattr(model, self._SORT_COLUMNS[sort])
            if sort == "title":
                key = func.lower(key)
        order = [key.desc() if descending else key.asc(), model.id.desc() if descending else model.id.asc()]
        if sort == "due":
            order.insert(0, model.due_at.is_(None))          # tasks with no due date go last either way
        with self.db.session() as session:
            total = session.scalar(select(func.count()).select_from(model).where(*conditions))
            rows = session.scalars(select(model).where(*conditions).order_by(*order).limit(limit).offset(offset))
            return [self._to_dict(row) for row in rows], int(total or 0)

    def update(self, record_id: str, changes: dict, expected_version: int | None = None,
               actor: str = "user") -> dict:
        """Change some fields.

        expected_version = the version the caller last saw. If the record has moved on since then:
        * other people changed *different* fields  -> both sets of changes are kept (merged);
        * someone changed one of *the same* fields -> ConflictError listing those fields.
        """
        changes = self._clean(changes, creating=False)
        try:
            with observability.track("store.update", kind=self.kind, record_id=record_id, actor=actor):
                with self.db.session() as session:
                    row = self._get_row(session, record_id)
                    if expected_version is not None and expected_version != row.version:
                        self._check_merge(session, row, changes, expected_version)
                    return self._apply(session, row, changes, "update", actor)
        except StaleDataError:
            # Another writer saved between our read and our write. Nothing was changed.
            raise ConflictError(f"{self.kind} '{record_id}' changed while saving; read it again and retry") from None

    def _check_merge(self, session: Session, row, changes: dict, expected_version: int) -> None:
        base = session.scalar(select(RecordHistory).where(
            RecordHistory.entity_type == self.kind, RecordHistory.entity_id == row.id,
            RecordHistory.version == expected_version,
        ))
        if base is None:
            raise ConflictError(f"version {expected_version} of this {self.kind} is unknown; read it again",
                                current_version=row.version)
        current = self._snapshot(row)
        changed_by_others = {f for f in self.editable if base.snapshot.get(f) != current.get(f)}
        clashes = sorted(
            f for f in changes
            if f in changed_by_others and _json_value(changes[f]) != current.get(f)
        )
        if clashes:
            raise ConflictError(
                f"{self.kind} '{row.id}' was changed by someone else (now version {row.version}); "
                f"conflicting field(s): {', '.join(clashes)}",
                fields=clashes, current_version=row.version,
            )

    def delete(self, record_id: str, actor: str = "user") -> dict:
        """Move to the trash. Nothing is lost until the trash is emptied (see retention)."""
        with observability.track("store.delete", kind=self.kind, record_id=record_id, actor=actor):
            with self.db.session() as session:
                row = self._get_row(session, record_id)
                row.deleted_at = utc_now()
                session.flush()
                self._write_history(session, row, "delete", {"deleted_at"}, actor)
                self._unindex(session, row)
                self._after_delete(session, row, actor)
                return self._to_dict(row)

    def undelete(self, record_id: str, actor: str = "user") -> dict:
        """Bring a record back from the trash."""
        with observability.track("store.undelete", kind=self.kind, record_id=record_id, actor=actor):
            with self.db.session() as session:
                row = self._get_row(session, record_id, include_deleted=True)
                if row.deleted_at is None:
                    return self._to_dict(row)
                deleted_at = row.deleted_at
                row.deleted_at = None
                session.flush()
                self._write_history(session, row, "undelete", {"deleted_at"}, actor)
                self._reindex(session, row)
                self._after_undelete(session, row, deleted_at, actor)
                return self._to_dict(row)

    def purge(self, record_id: str, actor: str = "retention") -> None:
        """Delete for good. Only allowed for records already in the trash. History goes too."""
        with observability.track("store.purge", kind=self.kind, record_id=record_id, actor=actor):
            with self.db.session() as session:
                row = self._get_row(session, record_id, include_deleted=True)
                if row.deleted_at is None:
                    raise DataValidationError(f"{self.kind} '{record_id}' is not in the trash; delete it first")
                self._before_purge(session, row)
                self._unindex(session, row)
                session.execute(sql_delete(RecordHistory).where(
                    RecordHistory.entity_type == self.kind, RecordHistory.entity_id == row.id))
                session.delete(row)

    def history(self, record_id: str) -> list[dict]:
        with self.db.session() as session:
            rows = session.scalars(
                select(RecordHistory)
                .where(RecordHistory.entity_type == self.kind, RecordHistory.entity_id == record_id)
                .order_by(RecordHistory.version)
            )
            return [
                {"version": h.version, "action": h.action, "changed_fields": h.changed_fields,
                 "actor": h.actor, "changed_at": h.changed_at, "snapshot": h.snapshot}
                for h in rows
            ]

    def restore_version(self, record_id: str, version: int, actor: str = "user") -> dict:
        """Make the record look like it did at an earlier version. This is saved as a NEW version,
        so the restore itself shows in the history and can be undone."""
        with observability.track("store.restore_version", kind=self.kind, record_id=record_id, version=version):
            with self.db.session() as session:
                row = self._get_row(session, record_id)
                old = session.scalar(select(RecordHistory).where(
                    RecordHistory.entity_type == self.kind, RecordHistory.entity_id == record_id,
                    RecordHistory.version == version,
                ))
                if old is None:
                    raise NotFoundError(f"{self.kind} version", f"{record_id}@{version}")
                values = {f: old.snapshot[f] for f in self.editable if f in old.snapshot}
                return self._apply(session, row, self._clean(values, creating=False), "restore", actor)

    # ---------- hooks for linked records (overridden where needed) ----------

    def _after_delete(self, session, row, actor):
        pass

    def _after_undelete(self, session, row, deleted_at, actor):
        pass

    def _before_purge(self, session, row):
        pass


# ======================= one repository per kind =======================

class ProjectRepository(Repository):
    kind, model = "project", Project
    editable = {"name", "description"}
    required = {"name"}
    text_fields = {"name", "description"}
    title_field = "name"

    def _after_delete(self, session, row, actor):
        # Rule: a project's tasks go to the trash with it; their history says "deleted with the project".
        for task in session.scalars(select(Task).where(Task.project_id == row.id, Task.deleted_at.is_(None))):
            task.deleted_at = row.deleted_at
            session.flush()
            TaskRepository(self.db)._write_history(session, task, "delete", {"deleted_at"}, f"{actor}:project")
            search.remove_record(session, "task", task.id)

    def _after_undelete(self, session, row, deleted_at, actor):
        # Only the tasks that went to the trash WITH the project come back. The time alone cannot tell:
        # Windows' clock often gives a task deleted on its own a moment earlier the very same time. So
        # the task's newest history entry must say it was deleted because of its project.
        tasks = TaskRepository(self.db)
        for task in session.scalars(select(Task).where(Task.project_id == row.id, Task.deleted_at == deleted_at)):
            last = session.scalars(
                select(RecordHistory).where(RecordHistory.entity_type == "task", RecordHistory.entity_id == task.id)
                .order_by(RecordHistory.version.desc()).limit(1)
            ).first()
            if last is None or last.action != "delete" or not last.actor.endswith(":project"):
                continue                                       # deleted on its own: stays in the trash
            task.deleted_at = None
            session.flush()
            tasks._write_history(session, task, "undelete", {"deleted_at"}, f"{actor}:project")
            tasks._reindex(session, task)

    def _before_purge(self, session, row):
        # The database deletes the tasks (ON DELETE CASCADE); we remove their history and index entries.
        task_ids = list(session.scalars(select(Task.id).where(Task.project_id == row.id)))
        for task_id in task_ids:
            search.remove_record(session, "task", task_id)
        if task_ids:
            session.execute(sql_delete(RecordHistory).where(
                RecordHistory.entity_type == "task", RecordHistory.entity_id.in_(task_ids)))


class TaskRepository(Repository):
    kind, model = "task", Task
    editable = {"project_id", "title", "notes", "status", "priority", "due_at"}
    required = {"title"}
    text_fields = {"title", "notes"}
    title_field = "title"
    search_fields = ("title", "notes")

    def _check(self, row, changed):
        try:
            TaskStatus(row.status)
            Priority(row.priority)
        except ValueError as exc:
            raise DataValidationError(f"task: {exc}") from None
        # Rule: completed_at records when a task was finished; reopening clears it.
        if "status" in changed:
            row.completed_at = utc_now() if row.status == TaskStatus.DONE else None


def _as_utc(value: datetime) -> datetime:
    """A stored time as a UTC moment (times without a zone are already UTC in the database)."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class EventRepository(Repository):
    kind, model = "event", Event
    editable = {"project_id", "title", "start_at", "end_at", "timezone", "location", "recurrence", "exceptions"}
    required = {"title", "start_at", "end_at"}
    text_fields = {"title", "location"}
    title_field = "title"

    def _check(self, row, changed):
        # Compare real moments (UTC), not wall clocks: two times in the same zone compare by their
        # wall-clock reading, so 02:30 -> 03:30 on a "spring forward" night looked fine but is 0 minutes.
        if _as_utc(row.end_at) <= _as_utc(row.start_at):
            raise DataValidationError("event: must end after it starts")
        try:
            ZoneInfo(row.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise DataValidationError(f"event: unknown time zone {row.timezone!r}") from None
        if row.exceptions is None:
            row.exceptions = {}
        if not isinstance(row.exceptions, dict):
            raise DataValidationError("event: exceptions must be an object")


class NoteRepository(Repository):
    kind, model = "note", Note
    editable = {"project_id", "title", "body", "tags", "pinned"}
    required = {"title"}
    text_fields = {"title", "body"}
    title_field = "title"
    search_fields = ("title", "body")


class WorkflowRepository(Repository):
    kind, model = "workflow", Workflow
    editable = {"name", "description", "definition", "enabled"}
    required = {"name"}
    text_fields = {"name", "description"}
    title_field = "name"


class MemoryRepository(Repository):
    kind, model = "memory", Memory
    editable = {"content", "category", "confidence", "source", "conversation_id", "pinned",
                # M7: where it came from, how sure and why, and what the tidy job did to it
                "status", "subject", "source_ref", "source_quote", "confidence_reason", "valid_until",
                "last_confirmed_at", "superseded_by", "merged_from", "flags"}
    required = {"content"}
    text_fields = {"content"}
    title_field = "content"

    def _check(self, row, changed):
        if not 0.0 <= row.confidence <= 1.0:
            raise DataValidationError("memory: confidence must be between 0 and 1")


class ConversationRepository(Repository):
    kind, model = "conversation", Conversation
    editable = {"title", "pinned"}
    required: set[str] = set()
    text_fields = {"title"}
    title_field = "title"

    def add_message(self, conversation_id: str, role: str, content: str, data: dict | None = None) -> dict:
        if role not in {"user", "assistant", "system", "tool"}:
            raise DataValidationError(f"message: unknown role {role!r}")
        if not isinstance(content, str) or not content.strip():
            raise DataValidationError("message: content must not be empty")
        with observability.track("store.add_message", conversation_id=conversation_id, role=role):
            with self.db.session() as session:
                self._get_row(session, conversation_id)          # must exist and not be in the trash
                # Messages are read back in time order, so each one gets a time later than the one
                # before it, even when the clock has not moved on (coarse on Windows; gap G46).
                created_at = utc_now()
                last = session.scalar(select(func.max(Message.created_at))
                                      .where(Message.conversation_id == conversation_id))
                if last is not None and created_at <= last:
                    created_at = last + timedelta(microseconds=1)
                message = Message(conversation_id=conversation_id, role=role, content=clean_text(content),
                                  created_at=created_at, data=data)
                session.add(message)
                session.flush()
                search.index_record(session, "message", message.id, "", message.content)
                # Plain table UPDATE: marks activity without creating a new conversation version.
                session.execute(
                    Conversation.__table__.update()
                    .where(Conversation.__table__.c.id == conversation_id)
                    .values(last_activity_at=utc_now())
                )
                return {c.key: getattr(message, c.key) for c in Message.__table__.columns}

    def messages(self, conversation_id: str) -> list[dict]:
        with self.db.session() as session:
            self._get_row(session, conversation_id)
            rows = session.scalars(
                select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
            )
            return [{c.key: getattr(m, c.key) for c in Message.__table__.columns} for m in rows]

    def _message_ids(self, session, conversation_id):
        return list(session.scalars(select(Message.id).where(Message.conversation_id == conversation_id)))

    def _after_delete(self, session, row, actor):
        for message_id in self._message_ids(session, row.id):     # hide messages from search
            search.remove_record(session, "message", message_id)

    def _after_undelete(self, session, row, deleted_at, actor):
        for message in session.scalars(select(Message).where(Message.conversation_id == row.id)):
            search.index_record(session, "message", message.id, "", message.content)

    def _before_purge(self, session, row):
        for message_id in self._message_ids(session, row.id):     # the DB deletes the messages (CASCADE)
            search.remove_record(session, "message", message_id)
