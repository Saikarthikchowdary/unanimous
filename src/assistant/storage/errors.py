"""Errors the data layer raises. Later layers (API, agents) turn these into user messages."""


class StorageError(Exception):
    pass


class NotFoundError(StorageError):
    def __init__(self, kind: str, record_id: str):
        super().__init__(f"{kind} '{record_id}' not found")
        self.kind = kind
        self.record_id = record_id


class DataValidationError(StorageError):
    """The values sent break a rule (unknown field, empty title, naive time...)."""


class ConflictError(StorageError):
    """Someone else changed the same field(s) since you read the record."""

    def __init__(self, message: str, fields: list[str] | None = None, current_version: int | None = None):
        super().__init__(message)
        self.fields = fields or []
        self.current_version = current_version
