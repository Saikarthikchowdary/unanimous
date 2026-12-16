"""M5: the LLM gateway's catalog (providers, models and prices), the user's model choices, a record
of every model request and every try behind it, feedback on replies, conversation summaries and
prompt versions. Messages get a `data` column (which assistant, model and requests made a reply).

The catalog starts with Anthropic's current models. Prices: US dollars per million tokens, as
published by Anthropic (checked 2026-11-03). A cache write costs 1.25 x the input price.
Change them any time with PATCH /api/v2/llm/models/{id} - old records keep the price they used.

Revision ID: 0005
Revises: 0004
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import UTCDateTime

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

PRICES_CHECKED = "2026-11-03"
ANTHROPIC_MODELS = [
    # id, display name, tier, input, output, cache read, cache write, long-context prices
    ("claude-fable-5-2", "Claude Fable 5.2", 5, "8", "40", "0.20", "10", None),
    ("claude-opus-5-5", "Claude Opus 5.5", 4, "4", "20", "0.20", "5", None),
    ("claude-sonnet-5-5", "Claude Sonnet 5.5", 3, "2", "10", "0.10", "2.50", None),
    ("claude-haiku-5-5", "Claude Haiku 5.5", 2, "0.10", "0.50", "0.01", "0.125",
     {"above_tokens": 100_000, "input": "0.50", "output": "2.50", "cache_read": "0.05", "cache_write": "0.625"}),
]


def upgrade() -> None:
    with op.batch_alter_table("messages") as batch:
        batch.add_column(sa.Column("data", sa.JSON(), nullable=True))

    providers = op.create_table(
        "llm_providers",
        sa.Column("name", sa.String(40), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("package", sa.String(100)),
        sa.Column("key_env", sa.String(100)),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    models = op.create_table(
        "llm_models",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("provider", sa.String(40), sa.ForeignKey("llm_providers.name"), nullable=False),
        sa.Column("display_name", sa.String(100), nullable=False),
        sa.Column("tier", sa.Integer(), nullable=False),
        sa.Column("input_price", sa.String(20), nullable=False),
        sa.Column("output_price", sa.String(20), nullable=False),
        sa.Column("cache_read_price", sa.String(20), nullable=False),
        sa.Column("cache_write_price", sa.String(20), nullable=False),
        sa.Column("long_context", sa.JSON()),
        sa.Column("context_window", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("price_checked_on", sa.String(10)),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_llm_models_provider", "llm_models", ["provider"])
    state = op.create_table(
        "llm_state",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("value", sa.JSON()),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "llm_requests",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("started_at", UTCDateTime(), nullable=False),
        sa.Column("finished_at", UTCDateTime()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("assistant", sa.String(40)),
        sa.Column("conversation_id", sa.String(32)),
        sa.Column("turn_id", sa.String(32)),
        sa.Column("prompt_version", sa.String(20)),
        sa.Column("requested_model", sa.String(100), nullable=False),
        sa.Column("model_reason", sa.Text(), nullable=False),
        sa.Column("final_model", sa.String(100)),
        sa.Column("final_provider", sa.String(40)),
        sa.Column("input", sa.JSON(), nullable=False),
        sa.Column("output", sa.JSON()),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.String(30), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error_kind", sa.String(30)),
        sa.Column("error", sa.Text()),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("explanation", sa.JSON()),
    )
    for column in ("started_at", "assistant", "conversation_id", "turn_id"):
        op.create_index(f"ix_llm_requests_{column}", "llm_requests", [column])
    op.create_table(
        "llm_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("request_id", sa.String(32), sa.ForeignKey("llm_requests.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("provider", sa.String(40)),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_kind", sa.String(30)),
        sa.Column("error", sa.Text()),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.String(30), nullable=False),
        sa.Column("prices", sa.JSON()),
        sa.Column("started_at", UTCDateTime(), nullable=False),
        sa.Column("duration_ms", sa.Float()),
        sa.Column("waited_ms", sa.Float()),
    )
    op.create_index("ix_llm_attempts_request_id", "llm_attempts", ["request_id"])
    op.create_index("ix_llm_attempts_started_at", "llm_attempts", ["started_at"])
    op.create_table(
        "message_feedback",
        sa.Column("message_id", sa.String(32), sa.ForeignKey("messages.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("rating", sa.String(10), nullable=False),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "conversation_summaries",
        sa.Column("conversation_id", sa.String(32), sa.ForeignKey("conversations.id", ondelete="CASCADE"),
                  primary_key=True),
        sa.Column("upto_message_id", sa.String(32), nullable=False),
        sa.Column("messages_covered", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("model", sa.String(100)),
        sa.Column("request_id", sa.String(32)),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "prompt_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("assistant", sa.String(40), nullable=False),
        sa.Column("version", sa.String(20), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("first_used_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ux_prompt_versions", "prompt_versions", ["assistant", "version"], unique=True)

    now = datetime.now(UTC)
    op.bulk_insert(providers, [{"name": "anthropic", "kind": "anthropic", "package": "langchain_anthropic",
                                "key_env": "ANTHROPIC_API_KEY", "enabled": True, "created_at": now,
                                "updated_at": now}])
    op.bulk_insert(models, [
        {"id": model_id, "provider": "anthropic", "display_name": name, "tier": tier, "input_price": price_in,
         "output_price": price_out, "cache_read_price": cache_read, "cache_write_price": cache_write,
         "long_context": long_context, "context_window": 1_000_000, "enabled": True,
         "price_checked_on": PRICES_CHECKED, "notes": "", "created_at": now, "updated_at": now}
        for model_id, name, tier, price_in, price_out, cache_read, cache_write, long_context in ANTHROPIC_MODELS
    ])
    op.bulk_insert(state, [{"key": "default_model", "value": "claude-opus-5-5", "updated_at": now}])


def downgrade() -> None:
    for table in ("prompt_versions", "conversation_summaries", "message_feedback", "llm_attempts",
                  "llm_requests", "llm_state", "llm_models", "llm_providers"):
        op.drop_table(table)
    with op.batch_alter_table("messages") as batch:
        batch.drop_column("data")
