"""The data layer. Everything outside this package uses DataStore and the errors below."""

from pathlib import Path

from sqlalchemy import select

from assistant.storage import migrate, retention, search
from assistant.storage.db import Database
from assistant.storage.errors import ConflictError, DataValidationError, NotFoundError, StorageError
from assistant.storage.hooklog import HookLog
from assistant.storage.idempotency import IdempotencyStore
from assistant.storage.jobs import JobStore
from assistant.storage.knowledge import KnowledgeStore
from assistant.storage.workflows import MeetingStore, RunStore
from assistant.storage.llm import LLMStore
from assistant.storage.models import COUNTED_TABLES, TableVersion
from assistant.storage.repository import (
    ConversationRepository, EventRepository, MemoryRepository, NoteRepository, ProjectRepository,
    TaskRepository, WorkflowRepository,
)
from assistant.storage.schedules import NotificationStore, ScheduleStore
from assistant.storage.trust import TrustStore
from assistant.storage.uploads import UploadStore

__all__ = ["DataStore", "open_store", "ConflictError", "DataValidationError", "NotFoundError", "StorageError"]


class DataStore:
    """One object that gives access to every kind of record, plus search."""

    def __init__(self, db: Database):
        self.db = db
        self.projects = ProjectRepository(db)
        self.tasks = TaskRepository(db)
        self.events = EventRepository(db)
        self.notes = NoteRepository(db)
        self.conversations = ConversationRepository(db)
        self.workflows = WorkflowRepository(db)
        self.memories = MemoryRepository(db)
        self.repositories = {r.kind: r for r in (
            self.projects, self.tasks, self.events, self.notes,
            self.conversations, self.workflows, self.memories)}
        self.idempotency = IdempotencyStore(db)       # M3: safe retries of writes
        self.hook_log = HookLog(db)                   # M3: what local scripts were told
        self.jobs = JobStore(db)                      # M4: the background job queue
        self.schedules = ScheduleStore(db)            # M4: reminders, daily briefing, maintenance
        self.notifications = NotificationStore(db)    # M4: what the user should see
        self.uploads = UploadStore(db)                # M4: files arriving in pieces
        self.llm = LLMStore(db)                       # M5: models, prices, usage records, feedback
        self.knowledge = KnowledgeStore(db)           # M6: documents, passages, vectors, contradictions
        self.runs = RunStore(db)                      # M7: runs of the multi-step assistants
        self.meetings = MeetingStore(db)              # M7: meetings, commitments, forgotten facts
        self.trust = TrustStore(db)                   # UI M8: rules, approvals, audit, hidden details

    def fingerprint(self, *tables: str) -> tuple:
        """Changes whenever anything in these tables changes (M4 caching): each table's change
        counter, kept by the database on every insert, update and delete - by any process."""
        unknown = set(tables) - set(COUNTED_TABLES)
        if unknown:
            raise ValueError(f"no change counter for {sorted(unknown)}")
        with self.db.session() as session:
            rows = dict(session.execute(select(TableVersion.name, TableVersion.version)
                                        .where(TableVersion.name.in_(tables))).all())
        return tuple((name, rows.get(name)) for name in tables)

    def search(self, text: str, kinds=None, limit: int = 20) -> list[dict]:
        with self.db.session() as session:
            return search.search(session, text, kinds, limit)

    def close(self) -> None:
        self.db.close()


def open_store(db_path: Path, backups_dir: Path) -> DataStore:
    """Upgrade the database to the latest schema (backing it up first), then open it."""
    migrate.upgrade(db_path, backups_dir)
    return DataStore(Database(db_path))
