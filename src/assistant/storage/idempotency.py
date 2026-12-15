"""Safe retries: remember the answer to each write that carried an Idempotency-Key.

A client (e.g. Aisha's import script) sends the same key again when it retries. Then:
* same key, same request, first one finished  -> "replay": send back the stored answer, do nothing;
* same key, same request, first one still running -> "in_progress": ask the client to wait;
* same key, DIFFERENT request                  -> "mismatch": refuse (the key was reused by mistake);
* new key                                      -> "new": do the work, then finish() stores the answer.
Only successful answers are stored; after a failure the key is released so a retry can try again.
"""

from datetime import timedelta

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError

from assistant.domain import utc_now
from assistant.storage.db import Database
from assistant.storage.models import IdempotencyRecord

KEEP_FOR = timedelta(hours=24)            # retries later than this are treated as new requests
STUCK_AFTER = timedelta(minutes=5)        # an "in progress" older than this was cut off by a crash


class IdempotencyStore:
    def __init__(self, db: Database):
        self.db = db

    def begin(self, key: str, request_hash: str) -> tuple[str, dict | None]:
        now = utc_now()
        try:
            with self.db.session() as session:
                row = session.get(IdempotencyRecord, key)
                if row is not None and now - row.created_at > KEEP_FOR:
                    session.delete(row)                       # expired: forget it
                    session.flush()
                    row = None
                if row is None:
                    session.add(IdempotencyRecord(key=key, request_hash=request_hash, state="in_progress",
                                                  created_at=now))
                    return "new", None
                if row.request_hash != request_hash:
                    return "mismatch", None
                if row.state == "done":
                    return "replay", {"status_code": row.status_code, **(row.response or {})}
                if now - row.created_at > STUCK_AFTER:        # the first try died half-way
                    row.created_at = now
                    return "new", None
                return "in_progress", None
        except IntegrityError:                                # two retries arrived at the same moment
            return "in_progress", None

    def finish(self, key: str, status_code: int, body, headers: dict) -> None:
        with self.db.session() as session:
            row = session.get(IdempotencyRecord, key)
            if row is not None:
                row.state, row.status_code = "done", status_code
                row.response = {"body": body, "headers": headers}

    def release(self, key: str) -> None:
        with self.db.session() as session:
            session.execute(delete(IdempotencyRecord).where(IdempotencyRecord.key == key))

    def prune(self, now=None) -> int:
        cutoff = (now or utc_now()) - KEEP_FOR
        with self.db.session() as session:
            return session.execute(delete(IdempotencyRecord).where(IdempotencyRecord.created_at < cutoff)).rowcount
