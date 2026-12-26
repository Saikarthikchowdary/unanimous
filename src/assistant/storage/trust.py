"""UI M8 storage: rules and switches, approvals, the audit record (a hash chain) and hidden items."""

import hashlib
import json
from datetime import datetime

from sqlalchemy import delete, func, or_, select

from assistant.domain import new_id, utc_now
from assistant.storage.errors import NotFoundError
from assistant.storage.models import Approval, AuditEntry, HiddenItem, TrustState

GENESIS = "0" * 64


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


def _stamp(moment: datetime) -> str:
    return moment.replace(microsecond=(moment.microsecond // 1000) * 1000).isoformat(timespec="milliseconds")


def entry_hash(prev_hash: str, entry: dict) -> str:
    """The hash of one entry: its content (in a fixed order) and the hash before it."""
    body = {"id": entry["id"], "at": _stamp(entry["at"]), "actor": entry["actor"], "action": entry["action"],
            "target": entry["target"], "decision": entry["decision"], "rule": entry["rule"],
            "details": entry["details"]}
    text = prev_hash + json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TrustStore:
    def __init__(self, db):
        self.db = db

    # ---- small settings ----
    def get_state(self, key: str, default=None):
        with self.db.session() as session:
            row = session.get(TrustState, key)
            return row.value if row is not None else default

    def put_state(self, key: str, value) -> None:
        with self.db.session() as session:
            row = session.get(TrustState, key)
            if row is None:
                session.add(TrustState(key=key, value=value))
            else:
                row.value = value

    # ---- approvals ----
    def add_approval(self, values: dict) -> dict:
        with self.db.session() as session:
            row = Approval(id=new_id(), **values)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def get_approval(self, approval_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(Approval, approval_id)
            if row is None:
                raise NotFoundError("approval", approval_id)
            return _as_dict(row)

    def update_approval(self, approval_id: str, **changes) -> dict:
        with self.db.session() as session:
            row = session.get(Approval, approval_id)
            if row is None:
                raise NotFoundError("approval", approval_id)
            for key, value in changes.items():
                setattr(row, key, value)
            session.flush()
            return _as_dict(row)

    def approvals(self, status: str | None = None, limit: int = 100) -> list[dict]:
        query = select(Approval).order_by(Approval.created_at.desc()).limit(limit)
        if status:
            query = query.where(Approval.status == status)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    # ---- audit ----
    def audit_add(self, actor: str, action: str, target: str, decision: str, rule: str = "",
                  details: dict | None = None) -> dict:
        with self.db.session() as session:
            last = session.scalars(select(AuditEntry).order_by(AuditEntry.id.desc()).limit(1)).first()
            prev = last.hash if last is not None else GENESIS
            row = AuditEntry(at=utc_now(), actor=actor[:60], action=action, target=target, decision=decision,
                             rule=rule[:40], details=details or {}, prev_hash=prev, hash="")
            session.add(row)
            session.flush()
            row.at = datetime.fromisoformat(_stamp(row.at))
            row.hash = entry_hash(prev, _as_dict(row))
            session.flush()
            return _as_dict(row)

    def audit_page(self, q: str = "", actor: str = "", decision: str = "", since: datetime | None = None,
                   before_id: int | None = None, limit: int = 100) -> tuple[list[dict], int]:
        filters = []
        if q:
            like = f"%{q}%"
            filters.append(or_(AuditEntry.action.ilike(like), AuditEntry.target.ilike(like),
                               AuditEntry.actor.ilike(like), AuditEntry.rule.ilike(like)))
        if actor:
            filters.append(AuditEntry.actor == actor)
        if decision:
            filters.append(AuditEntry.decision == decision)
        if since:
            filters.append(AuditEntry.at >= since)
        with self.db.session() as session:
            total = session.scalar(select(func.count()).select_from(AuditEntry).where(*filters))
            query = select(AuditEntry).where(*filters).order_by(AuditEntry.id.desc()).limit(limit)
            if before_id:
                query = query.where(AuditEntry.id < before_id)
            return [_as_dict(r) for r in session.scalars(query)], total

    def audit_actors(self) -> list[str]:
        with self.db.session() as session:
            return list(session.scalars(select(AuditEntry.actor).distinct().order_by(AuditEntry.actor)))

    def audit_verify(self) -> dict:
        """Walk the whole chain. A changed entry no longer matches its hash; a removed one leaves a gap
        and breaks the next entry's link."""
        checked, problems, prev, expected_id = 0, [], GENESIS, None
        with self.db.session() as session:
            for row in session.scalars(select(AuditEntry).order_by(AuditEntry.id)).yield_per(1000):
                entry = _as_dict(row)
                checked += 1
                if expected_id is not None and entry["id"] != expected_id:
                    problems.append({"id": expected_id, "problem": f"entries {expected_id} to {entry['id'] - 1} "
                                                                  f"were removed"})
                if entry["prev_hash"] != prev:
                    if not problems or problems[-1]["id"] != expected_id:
                        problems.append({"id": entry["id"], "problem": "its link to the entry before it is broken"})
                elif entry_hash(prev, entry) != entry["hash"]:
                    problems.append({"id": entry["id"], "problem": "it was changed after it was written"})
                prev, expected_id = entry["hash"], entry["id"] + 1
                if len(problems) >= 20:
                    break
        return {"ok": not problems, "checked": checked, "problems": problems,
                "first_bad": problems[0] if problems else None}

    # ---- hidden personal details ----
    def hidden(self, conversation_id: str | None = None) -> list[dict]:
        query = select(HiddenItem).order_by(HiddenItem.created_at, HiddenItem.label)
        if conversation_id:
            query = query.where(HiddenItem.conversation_id == conversation_id)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    def add_hidden(self, conversation_id: str, kind: str, label: str, value: str) -> dict:
        with self.db.session() as session:
            row = HiddenItem(id=new_id(), conversation_id=conversation_id, kind=kind, label=label, value=value,
                             unhidden=False, created_at=utc_now())
            session.add(row)
            session.flush()
            return _as_dict(row)

    def set_unhidden(self, item_id: str, unhidden: bool) -> dict:
        with self.db.session() as session:
            row = session.get(HiddenItem, item_id)
            if row is None:
                raise NotFoundError("hidden item", item_id)
            row.unhidden = unhidden
            session.flush()
            return _as_dict(row)

    def clear_all(self) -> None:
        with self.db.session() as session:
            for model in (HiddenItem, Approval, AuditEntry, TrustState):
                session.execute(delete(model))
