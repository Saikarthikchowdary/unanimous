"""M5 storage: the model catalog, the user's model choices, usage records, feedback and summaries.

Money is kept as exact decimal text ("0.000123") and added up with Python's Decimal, so a month of
small costs adds up to exactly what the single costs say (floating point would drift).
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from assistant.domain import utc_now
from assistant.storage.db import Database
from assistant.storage.errors import DataValidationError, NotFoundError
from assistant.storage.models import (
    ConversationSummary, LLMAttempt, LLMModel, LLMProvider, LLMRequest, LLMState, Message, MessageFeedback,
    PromptVersion,
)

GROUPS = ("model", "provider", "assistant", "purpose", "day", "prompt_version", "status")
MAX_ERROR_CHARS = 1000


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


def money(value) -> str:
    """Decimal -> plain text without exponent, e.g. Decimal('1.2E-7') -> '0.00000012'."""
    text = format(Decimal(value).normalize(), "f")
    return "0" if text in ("-0", "") else text


class LLMStore:
    def __init__(self, db: Database):
        self.db = db

    # ---------------- providers ----------------

    def providers(self) -> list[dict]:
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(select(LLMProvider).order_by(LLMProvider.name))]

    def provider(self, name: str) -> dict | None:
        with self.db.session() as session:
            row = session.get(LLMProvider, name)
            return _as_dict(row) if row else None

    def add_provider(self, values: dict) -> dict:
        with self.db.session() as session:
            if session.get(LLMProvider, values["name"]) is not None:
                raise DataValidationError(f"provider {values['name']!r} already exists")
            row = LLMProvider(**values)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def update_provider(self, name: str, changes: dict) -> dict:
        with self.db.session() as session:
            row = session.get(LLMProvider, name)
            if row is None:
                raise NotFoundError("provider", name)
            for key, value in changes.items():
                setattr(row, key, value)
            row.updated_at = utc_now()
            session.flush()
            return _as_dict(row)

    # ---------------- models ----------------

    def models(self, provider: str | None = None) -> list[dict]:
        query = select(LLMModel).order_by(LLMModel.provider, LLMModel.tier.desc(), LLMModel.id)
        if provider:
            query = query.where(LLMModel.provider == provider)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    def model(self, model_id: str) -> dict | None:
        with self.db.session() as session:
            row = session.get(LLMModel, model_id)
            return _as_dict(row) if row else None

    def add_model(self, values: dict) -> dict:
        with self.db.session() as session:
            if session.get(LLMModel, values["id"]) is not None:
                raise DataValidationError(f"model {values['id']!r} already exists; change it with PATCH")
            if session.get(LLMProvider, values["provider"]) is None:
                raise NotFoundError("provider", values["provider"])
            row = LLMModel(**values)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def update_model(self, model_id: str, changes: dict) -> dict:
        with self.db.session() as session:
            row = session.get(LLMModel, model_id)
            if row is None:
                raise NotFoundError("model", model_id)
            for key, value in changes.items():
                setattr(row, key, value)
            row.updated_at = utc_now()
            session.flush()
            return _as_dict(row)

    # ---------------- the user's choices ----------------

    def get_state(self, key: str, default=None):
        with self.db.session() as session:
            row = session.get(LLMState, key)
            return default if row is None else row.value

    def set_state(self, key: str, value) -> None:
        with self.db.session() as session:
            row = session.get(LLMState, key)
            if value is None:
                if row is not None:
                    session.delete(row)
                return
            if row is None:
                session.add(LLMState(key=key, value=value, updated_at=utc_now()))
            else:
                row.value, row.updated_at = value, utc_now()

    def state_items(self, prefix: str) -> dict:
        with self.db.session() as session:
            rows = session.scalars(select(LLMState).where(LLMState.key.startswith(prefix)))
            return {r.key[len(prefix):]: r.value for r in rows}

    # ---------------- requests and attempts ----------------

    def start_request(self, values: dict) -> str:
        with self.db.session() as session:
            row = LLMRequest(status="running", started_at=utc_now(), **values)
            session.add(row)
            session.flush()
            return row.id

    def add_attempt(self, request_id: str, values: dict) -> dict:
        values = dict(values)
        if values.get("error"):
            values["error"] = values["error"][:MAX_ERROR_CHARS]
        with self.db.session() as session:
            n = (session.scalar(select(func.max(LLMAttempt.n)).where(LLMAttempt.request_id == request_id)) or 0) + 1
            row = LLMAttempt(request_id=request_id, n=n, **values)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def finish_request(self, request_id: str, values: dict) -> dict:
        """Close a request: its totals are the sum of all its attempts (failed ones included)."""
        values = dict(values)
        if values.get("error"):
            values["error"] = values["error"][:MAX_ERROR_CHARS]
        with self.db.session() as session:
            row = session.get(LLMRequest, request_id)
            attempts = list(session.scalars(select(LLMAttempt).where(LLMAttempt.request_id == request_id)))
            row.attempts = len(attempts)
            for field in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
                setattr(row, field, sum(getattr(a, field) for a in attempts))
            row.cost_usd = money(sum((Decimal(a.cost_usd) for a in attempts), Decimal(0)))
            row.finished_at = utc_now()
            for key, value in values.items():
                setattr(row, key, value)
            session.flush()
            return _as_dict(row)

    def request(self, request_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(LLMRequest, request_id)
            if row is None:
                raise NotFoundError("llm_request", request_id)
            result = _as_dict(row)
            result["tries"] = [_as_dict(a) for a in session.scalars(
                select(LLMAttempt).where(LLMAttempt.request_id == request_id).order_by(LLMAttempt.n))]
            return result

    def list_requests(self, *, conversation_id=None, turn_id=None, assistant=None, status=None,
                      limit: int = 50, offset: int = 0) -> list[dict]:
        query = select(LLMRequest).order_by(LLMRequest.started_at.desc(), LLMRequest.id.desc())
        for column, value in ((LLMRequest.conversation_id, conversation_id), (LLMRequest.turn_id, turn_id),
                              (LLMRequest.assistant, assistant), (LLMRequest.status, status)):
            if value is not None:
                query = query.where(column == value)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query.limit(limit).offset(offset))]

    def mark_interrupted(self) -> int:
        """Requests still 'running' when the app starts were cut off by a stop or a crash."""
        with self.db.session() as session:
            result = session.execute(update(LLMRequest).where(LLMRequest.status == "running").values(
                status="failed", error_kind="interrupted", error="the app stopped during this request",
                finished_at=utc_now()))
            return result.rowcount

    # ---------------- usage: where did the money go? ----------------

    def usage(self, since: datetime | None = None, until: datetime | None = None,
              group_by: str = "model", timezone=None) -> dict:
        """Totals over every attempt (failed ones cost time and sometimes tokens too), grouped."""
        if group_by not in GROUPS:
            raise DataValidationError(f"group_by must be one of {list(GROUPS)}")
        query = select(LLMAttempt, LLMRequest).join(LLMRequest, LLMAttempt.request_id == LLMRequest.id)
        if since is not None:
            query = query.where(LLMAttempt.started_at >= since)
        if until is not None:
            query = query.where(LLMAttempt.started_at < until)
        groups: dict = defaultdict(lambda: {"cost": Decimal(0), "attempts": 0, "failed_attempts": 0,
                                            "skipped_attempts": 0, "requests": set(), "failed_requests": set(),
                                            "input_tokens": 0, "output_tokens": 0,
                                            "cache_read_tokens": 0, "cache_write_tokens": 0})
        total = groups["__total__"]
        with self.db.session() as session:
            for attempt, request in session.execute(query):
                key = {
                    "model": attempt.model, "provider": attempt.provider, "assistant": request.assistant,
                    "purpose": request.purpose, "prompt_version": request.prompt_version,
                    "status": attempt.status,
                    "day": (attempt.started_at.astimezone(timezone) if timezone else attempt.started_at).date()
                    .isoformat(),
                }[group_by] or "(none)"
                for bucket in (groups[key], total):
                    bucket["cost"] += Decimal(attempt.cost_usd)
                    bucket["attempts"] += 1
                    bucket["failed_attempts"] += attempt.status == "failed"
                    bucket["skipped_attempts"] += attempt.status == "skipped"
                    bucket["requests"].add(request.id)
                    if request.status == "failed":
                        bucket["failed_requests"].add(request.id)
                    for field in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
                        bucket[field] += getattr(attempt, field)

        def shown(bucket: dict) -> dict:
            return {**{k: v for k, v in bucket.items() if k not in ("cost", "requests", "failed_requests")},
                    "cost_usd": money(bucket["cost"]), "requests": len(bucket["requests"]),
                    "failed_requests": len(bucket["failed_requests"])}

        total = groups.pop("__total__")
        rows = sorted(({group_by: k, **shown(v)} for k, v in groups.items()),
                      key=lambda r: Decimal(r["cost_usd"]), reverse=True)
        return {"total_cost_usd": money(total["cost"]), **{k: v for k, v in shown(total).items()
                                                           if k != "cost_usd"},
                "group_by": group_by, "groups": rows}

    def turns(self, since: datetime | None = None, until: datetime | None = None) -> list[dict]:
        """Every request with its tries, oldest first (the usage report explains costly turns from these)."""
        query = select(LLMRequest).order_by(LLMRequest.started_at)
        if since is not None:
            query = query.where(LLMRequest.started_at >= since)
        if until is not None:
            query = query.where(LLMRequest.started_at < until)
        with self.db.session() as session:
            requests = [_as_dict(r) for r in session.scalars(query)]
            ids = [r["id"] for r in requests]
            tries = defaultdict(list)
            for chunk in range(0, len(ids), 500):
                for attempt in session.scalars(select(LLMAttempt).where(
                        LLMAttempt.request_id.in_(ids[chunk:chunk + 500])).order_by(LLMAttempt.n)):
                    tries[attempt.request_id].append(_as_dict(attempt))
        for request in requests:
            request["tries"] = tries[request["id"]]
        return requests

    # ---------------- feedback and prompt versions ----------------

    def set_feedback(self, message_id: str, rating: str, comment: str = "") -> dict:
        if rating not in ("up", "down"):
            raise DataValidationError("rating must be 'up' or 'down'")
        with self.db.session() as session:
            message = session.get(Message, message_id)
            if message is None:
                raise NotFoundError("message", message_id)
            if message.role != "assistant":
                raise DataValidationError("only assistant replies can be rated")
            row = session.get(MessageFeedback, message_id)
            if row is None:
                row = MessageFeedback(message_id=message_id, rating=rating, comment=comment)
                session.add(row)
            else:
                row.rating, row.comment, row.updated_at = rating, comment, utc_now()
            session.flush()
            return _as_dict(row)

    def feedback(self, message_ids: list[str]) -> dict:
        if not message_ids:
            return {}
        with self.db.session() as session:
            rows = session.scalars(select(MessageFeedback).where(MessageFeedback.message_id.in_(message_ids)))
            return {r.message_id: _as_dict(r) for r in rows}

    def record_prompt_version(self, assistant: str, version: str, text: str) -> None:
        with self.db.session() as session:
            exists = session.scalar(select(PromptVersion.id).where(PromptVersion.assistant == assistant,
                                                                   PromptVersion.version == version))
            if exists is not None:
                return
            try:
                with session.begin_nested():
                    session.add(PromptVersion(assistant=assistant, version=version, text=text))
            except IntegrityError:
                pass                                        # another thread saved it first

    def prompt_versions(self, assistant: str | None = None) -> list[dict]:
        query = select(PromptVersion).order_by(PromptVersion.assistant, PromptVersion.first_used_at)
        if assistant:
            query = query.where(PromptVersion.assistant == assistant)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    def prompt_stats(self, assistant: str | None = None) -> list[dict]:
        """Per assistant and prompt version: replies, thumbs up/down, failures, cost and tokens per reply."""
        stats: dict = defaultdict(lambda: {"replies": 0, "up": 0, "down": 0, "comments": [], "turns": set(),
                                           "failed_requests": 0, "cost": Decimal(0), "input_tokens": 0,
                                           "output_tokens": 0, "model_calls": 0})
        with self.db.session() as session:
            replies = session.execute(
                select(Message, MessageFeedback).outerjoin(MessageFeedback, MessageFeedback.message_id == Message.id)
                .where(Message.role == "assistant", Message.data.is_not(None)))
            for message, feedback in replies:
                data = message.data or {}
                if not data.get("assistant") or (assistant and data["assistant"] != assistant):
                    continue
                bucket = stats[(data["assistant"], data.get("prompt_version"))]
                bucket["replies"] += 1
                if feedback is not None:
                    bucket[feedback.rating] += 1
                    if feedback.comment:
                        bucket["comments"].append({"rating": feedback.rating, "comment": feedback.comment})
            query = select(LLMRequest).where(LLMRequest.assistant.is_not(None), LLMRequest.purpose == "chat")
            if assistant:
                query = query.where(LLMRequest.assistant == assistant)
            for request in session.scalars(query):
                bucket = stats[(request.assistant, request.prompt_version)]
                bucket["turns"].add(request.turn_id)
                bucket["model_calls"] += 1
                bucket["failed_requests"] += request.status == "failed"
                bucket["cost"] += Decimal(request.cost_usd)
                bucket["input_tokens"] += request.input_tokens
                bucket["output_tokens"] += request.output_tokens
        rows = []
        for (name, version), bucket in stats.items():
            turns = len(bucket["turns"]) or 1
            rated = bucket["up"] + bucket["down"]
            rows.append({
                "assistant": name, "prompt_version": version, "replies": bucket["replies"],
                "thumbs_up": bucket["up"], "thumbs_down": bucket["down"],
                "share_up": round(bucket["up"] / rated, 3) if rated else None,
                "comments": bucket["comments"][-10:], "failed_requests": bucket["failed_requests"],
                "model_calls": bucket["model_calls"], "cost_usd": money(bucket["cost"]),
                "cost_per_turn_usd": money(bucket["cost"] / turns),
                "input_tokens_per_turn": round(bucket["input_tokens"] / turns),
                "output_tokens_per_turn": round(bucket["output_tokens"] / turns),
            })
        return sorted(rows, key=lambda r: (r["assistant"], r["prompt_version"] or ""))

    # ---------------- conversation summaries ----------------

    def summary(self, conversation_id: str) -> dict | None:
        with self.db.session() as session:
            row = session.get(ConversationSummary, conversation_id)
            return _as_dict(row) if row else None

    def save_summary(self, conversation_id: str, values: dict) -> None:
        with self.db.session() as session:
            session.execute(delete(ConversationSummary).where(ConversationSummary.conversation_id == conversation_id))
            session.add(ConversationSummary(conversation_id=conversation_id, **values))
