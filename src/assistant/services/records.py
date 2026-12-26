"""What every kind of user record (task, event, note) shares in the service layer.

Rules that live here, so the API, the CLI and later the agents all get them:
* A change to an existing record must say which version the caller last saw (expected_version).
  "*" means "I know, overwrite whatever is there". Missing -> PreconditionRequired.
* Out-of-date update: the M2 merge rule applies (different fields are merged, the same field
  is a Conflict). Out-of-date delete: refused (PreconditionFailed) - nothing to merge.
* After a change, local scripts are told (hooks) - only for kinds that have hook events.
"""

from contextlib import contextmanager

from assistant.settings import HOOK_EVENTS
from assistant.storage import ConflictError, DataValidationError, NotFoundError
from assistant.services.errors import (
    Conflict, InvalidInput, NotFound, PreconditionFailed, PreconditionRequired,
)

ANY_VERSION = "*"


@contextmanager
def storage_errors():
    """Turn data-layer errors into service errors, so callers only need to know one family."""
    try:
        yield
    except NotFoundError as exc:
        raise NotFound(str(exc), kind=exc.kind, id=exc.record_id) from None
    except DataValidationError as exc:
        raise InvalidInput(str(exc)) from None
    except ConflictError as exc:
        raise Conflict(str(exc), fields=exc.fields, current_version=exc.current_version) from None


class RecordService:
    kind = ""

    def __init__(self, store, notify=None):
        self.store = store
        self.repo = store.repositories[self.kind]
        self._notify = notify

    # ---------- helpers ----------

    def emit(self, event: str, record: dict) -> None:
        if self._notify is not None and event in HOOK_EVENTS:
            self._notify(event, record)

    def _require_version(self, expected_version, record_id: str):
        """None = caller did not say which version it saw; "*" = overwrite on purpose."""
        if expected_version is None:
            raise PreconditionRequired(
                f"say which version of {self.kind} '{record_id}' you are changing (If-Match header)")
        return None if expected_version == ANY_VERSION else int(expected_version)

    # ---------- reading ----------

    def list_items(self, limit: int = 100, offset: int = 0, deleted: bool = False, **filters) -> list[dict]:
        with storage_errors():
            return self.repo.list_items(deleted=deleted, limit=limit, offset=offset, **filters)

    def browse(self, **options) -> tuple[list[dict], int]:
        """A searched, filtered and sorted page plus the total that match (see Repository.browse)."""
        with storage_errors():
            return self.repo.browse(**options)

    def get(self, record_id: str) -> dict:
        with storage_errors():
            return self.repo.get(record_id)

    def history(self, record_id: str) -> list[dict]:
        with storage_errors():
            self.repo.get(record_id, include_deleted=True)
            return self.repo.history(record_id)

    # ---------- writing ----------

    def prepare(self, values: dict, current: dict | None) -> dict:
        """Per-kind checks before a write. current is None when creating."""
        return values

    def create(self, values: dict, actor: str = "user", record_id: str | None = None) -> dict:
        values = self.prepare(dict(values), None)
        with storage_errors():
            record = self.repo.create(values, actor=actor, record_id=record_id)
        self.emit(f"{self.kind}.created", record)
        return record

    def update(self, record_id: str, changes: dict, expected_version, actor: str = "user") -> dict:
        version = self._require_version(expected_version, record_id)
        with storage_errors():
            before = self.repo.get(record_id)
            changes = self.prepare(dict(changes), before)
            after = self.repo.update(record_id, changes, expected_version=version, actor=actor)
        if after["version"] != before["version"]:
            self.emit(self.change_event(before, after), after)
        return after

    def change_event(self, before: dict, after: dict) -> str:
        return f"{self.kind}.updated"

    def delete(self, record_id: str, expected_version, actor: str = "user") -> dict:
        version = self._require_version(expected_version, record_id)
        with storage_errors():
            current = self.repo.get(record_id)
            if version is not None and current["version"] != version:
                raise PreconditionFailed(
                    f"{self.kind} '{record_id}' changed since you read it (now version {current['version']})",
                    current_version=current["version"])
            record = self.repo.delete(record_id, actor=actor)
        self.emit(f"{self.kind}.deleted", record)
        return record

    def undelete(self, record_id: str, actor: str = "user") -> dict:
        with storage_errors():
            record = self.repo.undelete(record_id, actor=actor)
        self.emit(f"{self.kind}.undeleted", record)
        return record

    def restore_version(self, record_id: str, version: int, expected_version, actor: str = "user") -> dict:
        expected = self._require_version(expected_version, record_id)
        with storage_errors():
            before = self.repo.get(record_id)
            if expected is not None and before["version"] != expected:
                raise PreconditionFailed(
                    f"{self.kind} '{record_id}' changed since you read it (now version {before['version']})",
                    current_version=before["version"])
            after = self.repo.restore_version(record_id, version, actor=actor)
        if after["version"] != before["version"]:
            self.emit(self.change_event(before, after), after)
        return after
