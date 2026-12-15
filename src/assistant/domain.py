"""Shared project terms: the things the assistant works with, and the rules every part follows.

Rules that apply to all of them:
* Times are timezone-aware and stored in UTC. Naive times ("10:00" with no zone) are refused.
* Text is kept exactly as the user wrote it, except invisible control characters are removed.
* Every saved shape has a schema_version. Old shapes are upgraded when loaded, so a note
  saved by the first release still opens in later ones.
"""

import re
import unicodedata
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo


class DomainError(ValueError):
    """Data that breaks one of the rules above."""


class TaskStatus(StrEnum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    CANCELLED = "cancelled"


class Priority(StrEnum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


# ---------- helpers every model uses ----------

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def new_id() -> str:
    return uuid.uuid4().hex


def utc_now() -> datetime:
    return datetime.now(UTC)


def clean_text(text: str) -> str:
    """Unify line endings and Unicode forms, drop invisible control characters."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = unicodedata.normalize("NFC", text)
    return _CONTROL_CHARS.sub("", text)


def to_utc(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None:
        raise DomainError(f"{field_name} must include a time zone (got {value.isoformat()})")
    return value.astimezone(UTC)


def to_local(value: datetime, timezone: str) -> datetime:
    """Show a stored UTC time in the user's time zone."""
    return value.astimezone(ZoneInfo(timezone))


def _parse_time(value):
    return datetime.fromisoformat(value) if isinstance(value, str) else value


def _to_dict(model) -> dict:
    data = asdict(model)
    for key, value in data.items():
        if isinstance(value, datetime):
            data[key] = value.isoformat()
    return data


def _upgrade(data: dict, current: int, upgrades: dict, kind: str) -> dict:
    """Apply upgrade steps one version at a time: v1 -> v2 -> ... -> current."""
    version = data.get("schema_version", 1)
    if version > current:
        raise DomainError(f"This {kind} was saved by a newer version (schema {version}); please upgrade the app")
    while version < current:
        data = upgrades[version](data)
        version += 1
        data["schema_version"] = version
    return data


# ---------- Note ----------

NOTE_SCHEMA = 2


def _note_v1_to_v2(data: dict) -> dict:
    # Release 1 stored the text as "text" and had no tags.
    data = dict(data)
    data["body"] = data.pop("text", "")
    data.setdefault("tags", [])
    return data


NOTE_UPGRADES = {1: _note_v1_to_v2}


@dataclass
class Note:
    title: str
    body: str = field(default="", repr=False)   # repr=False: printing a note never dumps its content
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    schema_version: int = NOTE_SCHEMA

    def __post_init__(self):
        self.title = clean_text(self.title).strip()
        self.body = clean_text(self.body)
        if not self.title:
            raise DomainError("A note needs a title")
        self.created_at = to_utc(self.created_at, "created_at")
        self.updated_at = to_utc(self.updated_at, "updated_at")

    def to_dict(self) -> dict:
        return _to_dict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Note":
        data = _upgrade(dict(data), NOTE_SCHEMA, NOTE_UPGRADES, "note")
        for key in ("created_at", "updated_at"):
            if key in data:
                data[key] = _parse_time(data[key])
        return cls(**data)


# ---------- Task ----------

TASK_SCHEMA = 1


@dataclass
class Task:
    title: str
    status: TaskStatus = TaskStatus.TODO
    priority: Priority = Priority.NORMAL
    due_at: datetime | None = None
    notes: str = field(default="", repr=False)
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    schema_version: int = TASK_SCHEMA

    def __post_init__(self):
        self.title = clean_text(self.title).strip()
        if not self.title:
            raise DomainError("A task needs a title")
        self.notes = clean_text(self.notes)
        self.status = TaskStatus(self.status)
        self.priority = Priority(self.priority)
        self.created_at = to_utc(self.created_at, "created_at")
        if self.due_at is not None:
            self.due_at = to_utc(self.due_at, "due_at")

    def to_dict(self) -> dict:
        return _to_dict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        data = _upgrade(dict(data), TASK_SCHEMA, {}, "task")
        for key in ("due_at", "created_at"):
            if data.get(key):
                data[key] = _parse_time(data[key])
        return cls(**data)


# ---------- Event ----------

EVENT_SCHEMA = 1


@dataclass
class Event:
    title: str
    start: datetime
    end: datetime
    timezone: str = "UTC"          # the zone the user thinks in for this event (for display)
    location: str = ""
    id: str = field(default_factory=new_id)
    schema_version: int = EVENT_SCHEMA

    def __post_init__(self):
        self.title = clean_text(self.title).strip()
        if not self.title:
            raise DomainError("An event needs a title")
        ZoneInfo(self.timezone)    # raises if the zone name is unknown
        self.start = to_utc(self.start, "start")
        self.end = to_utc(self.end, "end")
        if self.end <= self.start:
            raise DomainError("An event must end after it starts")

    @property
    def duration_minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)

    def local_start(self) -> datetime:
        return to_local(self.start, self.timezone)

    def local_end(self) -> datetime:
        return to_local(self.end, self.timezone)

    def to_dict(self) -> dict:
        return _to_dict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Event":
        data = _upgrade(dict(data), EVENT_SCHEMA, {}, "event")
        data["start"] = _parse_time(data["start"])
        data["end"] = _parse_time(data["end"])
        return cls(**data)
