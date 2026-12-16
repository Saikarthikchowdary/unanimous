"""Uploads in progress: how much of each file has arrived, so an interrupted upload can resume.

The bytes themselves are kept in <data_dir>/uploads/<id>.part (outside every workspace) until the
content check has passed; see assistant/services/uploads.py."""

from datetime import datetime

from sqlalchemy import delete, select, update

from assistant.storage.db import Database
from assistant.storage.errors import NotFoundError
from assistant.storage.models import Upload


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


class UploadStore:
    def __init__(self, db: Database):
        self.db = db

    def create(self, values: dict, now: datetime) -> dict:
        with self.db.session() as session:
            row = Upload(**values, received=0, created_at=now, updated_at=now)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def get(self, upload_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(Upload, upload_id)
            if row is None:
                raise NotFoundError("upload", upload_id)
            return _as_dict(row)

    def advance(self, upload_id: str, expected_received: int, new_received: int, now: datetime) -> bool:
        """Move the 'received' mark forward, only if nobody else did in between."""
        with self.db.session() as session:
            return session.execute(
                update(Upload).where(Upload.id == upload_id, Upload.received == expected_received,
                                     Upload.status == "receiving")
                .values(received=new_received, updated_at=now)).rowcount == 1

    def set(self, upload_id: str, now: datetime, **values) -> dict:
        with self.db.session() as session:
            row = session.get(Upload, upload_id)
            if row is None:
                raise NotFoundError("upload", upload_id)
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = now
            return _as_dict(row)

    def list_items(self, statuses=None, limit: int = 50) -> list[dict]:
        query = select(Upload).order_by(Upload.created_at.desc()).limit(limit)
        if statuses:
            query = query.where(Upload.status.in_(list(statuses)))
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    def expired(self, now: datetime) -> list[dict]:
        """Unfinished uploads past their expiry time."""
        with self.db.session() as session:
            rows = session.scalars(select(Upload).where(Upload.status == "receiving", Upload.expires_at < now))
            return [_as_dict(r) for r in rows]

    def prune(self, before: datetime) -> int:
        """Records of finished uploads (stored, rejected, cancelled, expired) older than `before`."""
        with self.db.session() as session:
            return session.execute(delete(Upload).where(
                Upload.status.not_in(["receiving", "checking"]), Upload.updated_at < before)).rowcount
