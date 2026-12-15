"""The data layer. Everything outside this package uses DataStore and the errors below."""

from pathlib import Path

from assistant.storage import migrate, retention, search
from assistant.storage.db import Database
from assistant.storage.errors import ConflictError, DataValidationError, NotFoundError, StorageError
from assistant.storage.hooklog import HookLog
from assistant.storage.idempotency import IdempotencyStore
from assistant.storage.repository import (
    ConversationRepository, EventRepository, MemoryRepository, NoteRepository, ProjectRepository,
    TaskRepository, WorkflowRepository,
)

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

    def search(self, text: str, kinds=None, limit: int = 20) -> list[dict]:
        with self.db.session() as session:
            return search.search(session, text, kinds, limit)

    def close(self) -> None:
        self.db.close()


def open_store(db_path: Path, backups_dir: Path) -> DataStore:
    """Upgrade the database to the latest schema (backing it up first), then open it."""
    migrate.upgrade(db_path, backups_dir)
    return DataStore(Database(db_path))
