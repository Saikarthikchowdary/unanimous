"""M7 storage: runs of the multi-step assistants, analysed meetings, commitments, and the fingerprints
of facts the user made us forget. (The steps of each run are LangGraph checkpoints in data/runs.db.)"""

import json

from sqlalchemy import String, cast, or_, select

from assistant.domain import new_id, utc_now
from assistant.storage.errors import NotFoundError
from assistant.storage.models import Commitment, LLMRequest, Meeting, MemoryBlock, WorkflowRun

FINISHED = ("succeeded", "partial", "failed", "cancelled")


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


class RunStore:
    def __init__(self, db):
        self.db = db

    def add(self, values: dict) -> dict:
        with self.db.session() as session:
            run_id = values.get("id") or new_id()
            row = WorkflowRun(**{"id": run_id, "thread_id": values.get("thread_id") or run_id, **values})
            session.add(row)
            session.flush()
            return _as_dict(row)

    def get(self, run_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(WorkflowRun, run_id)
            if row is None:
                raise NotFoundError("run", run_id)
            return _as_dict(row)

    def update(self, run_id: str, **changes) -> dict:
        with self.db.session() as session:
            row = session.get(WorkflowRun, run_id)
            if row is None:
                raise NotFoundError("run", run_id)
            for key, value in changes.items():
                setattr(row, key, value)
            row.updated_at = utc_now()
            session.flush()
            return _as_dict(row)

    def list(self, kind: str | None = None, status: str | None = None, thread_id: str | None = None,
             limit: int = 50) -> list[dict]:
        query = select(WorkflowRun).order_by(WorkflowRun.created_at.desc()).limit(limit)
        if kind:
            query = query.where(WorkflowRun.kind == kind)
        if status:
            query = query.where(WorkflowRun.status == status)
        if thread_id:
            query = query.where(WorkflowRun.thread_id == thread_id)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]


class MeetingStore:
    def __init__(self, db):
        self.db = db

    # ---------------- meetings ----------------

    def save_meeting(self, values: dict) -> dict:
        """Insert or replace (same id = same transcript)."""
        with self.db.session() as session:
            row = session.get(Meeting, values["id"])
            if row is None:
                row = Meeting(**values)
                session.add(row)
            else:
                for key, value in values.items():
                    setattr(row, key, value)
                row.updated_at = utc_now()
            session.flush()
            return _as_dict(row)

    def meeting(self, meeting_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(Meeting, meeting_id)
            if row is None:
                raise NotFoundError("meeting", meeting_id)
            return _as_dict(row)

    def meetings(self, series: str | None = None, limit: int = 200) -> list[dict]:
        query = select(Meeting).order_by(Meeting.held_on, Meeting.created_at).limit(limit)
        if series:
            query = query.where(Meeting.series == series)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    # ---------------- commitments ----------------

    def commitment(self, commitment_id: str) -> dict | None:
        with self.db.session() as session:
            row = session.get(Commitment, commitment_id)
            return _as_dict(row) if row else None

    def save_commitment(self, values: dict) -> dict:
        with self.db.session() as session:
            row = session.get(Commitment, values["id"])
            if row is None:
                row = Commitment(**values)
                session.add(row)
            else:
                for key, value in values.items():
                    setattr(row, key, value)
                row.updated_at = utc_now()
            session.flush()
            return _as_dict(row)

    def commitments(self, status: str | None = None, series: str | None = None,
                    meeting_id: str | None = None) -> list[dict]:
        query = select(Commitment).order_by(Commitment.created_at)
        if status:
            query = query.where(Commitment.status == status)
        if series:
            query = query.where(Commitment.series == series)
        if meeting_id:
            query = query.where(Commitment.meeting_id == meeting_id)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    # ---------------- forgetting for good ----------------

    def block(self, fingerprint: str) -> None:
        with self.db.session() as session:
            if session.get(MemoryBlock, fingerprint) is None:
                session.add(MemoryBlock(fingerprint=fingerprint))

    def unblock(self, fingerprint: str) -> None:
        with self.db.session() as session:
            row = session.get(MemoryBlock, fingerprint)
            if row is not None:
                session.delete(row)

    def blocked(self, fingerprint: str) -> bool:
        with self.db.session() as session:
            return session.get(MemoryBlock, fingerprint) is not None

    def scrub_llm_records(self, text: str, replacement: str = "[forgotten]") -> int:
        """Replace a forgotten fact's words in the stored model requests (their prompts carried it)."""
        needle = json.dumps(text)[1:-1]
        if len(text.strip()) < 4:
            return 0

        def clean(value):
            if isinstance(value, str):
                return value.replace(text, replacement)
            if isinstance(value, list):
                return [clean(v) for v in value]
            if isinstance(value, dict):
                return {k: clean(v) for k, v in value.items()}
            return value

        changed = 0
        with self.db.session() as session:
            rows = session.scalars(select(LLMRequest).where(or_(cast(LLMRequest.input, String).contains(needle),
                                                                cast(LLMRequest.output, String).contains(needle))))
            for row in rows:
                row.input, row.output = clean(row.input), clean(row.output)
                changed += 1
        return changed
