"""The record of what each local script (hook) was told, and whether it worked."""

from sqlalchemy import delete, select

from assistant.domain import utc_now
from assistant.storage.db import Database
from assistant.storage.errors import NotFoundError
from assistant.storage.models import HookDelivery


def _as_dict(row: HookDelivery) -> dict:
    return {c.key: getattr(row, c.key) for c in HookDelivery.__table__.columns}


class HookLog:
    def __init__(self, db: Database):
        self.db = db

    def add(self, hook: str, event: str, payload: dict) -> int:
        with self.db.session() as session:
            row = HookDelivery(hook=hook, event=event, payload=payload, status="pending", created_at=utc_now())
            session.add(row)
            session.flush()
            return row.id

    def finish(self, delivery_id: int, status: str, exit_code: int | None = None, error: str | None = None) -> None:
        with self.db.session() as session:
            row = session.get(HookDelivery, delivery_id)
            if row is not None:
                row.status, row.exit_code, row.error, row.finished_at = status, exit_code, error, utc_now()

    def get(self, delivery_id: int) -> dict:
        with self.db.session() as session:
            row = session.get(HookDelivery, delivery_id)
            if row is None:
                raise NotFoundError("hook delivery", str(delivery_id))
            return _as_dict(row)

    def recent(self, hook: str | None = None, limit: int = 50) -> list[dict]:
        query = select(HookDelivery).order_by(HookDelivery.id.desc()).limit(limit)
        if hook:
            query = query.where(HookDelivery.hook == hook)
        with self.db.session() as session:
            return [_as_dict(row) for row in session.scalars(query)]

    def prune(self, before) -> int:
        with self.db.session() as session:
            return session.execute(delete(HookDelivery).where(HookDelivery.created_at < before)).rowcount
