"""UI M8: safety, control and trust. trust_state (rules, dry-run switch, dismissed alerts),
approvals (actions waiting for the user), audit_log (hash-chained record of what was done and why)
and hidden_items (personal details replaced by labels before text left the machine).

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import UTCDateTime

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trust_state",
        sa.Column("key", sa.String(50), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
    )
    op.create_table(
        "approvals",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("assistant", sa.String(50), nullable=False),
        sa.Column("tool", sa.String(50), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("args", sa.JSON(), nullable=False),
        sa.Column("preview", sa.Text(), nullable=False),
        sa.Column("asked_by_user", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.String(20), nullable=False),
        sa.Column("rule_text", sa.Text(), nullable=False),
        sa.Column("risk", sa.String(10), nullable=False),
        sa.Column("conversation_id", sa.String(32)),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
        sa.Column("decided_at", UTCDateTime()),
    )
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("at", UTCDateTime(), nullable=False, index=True),
        sa.Column("actor", sa.String(60), nullable=False, index=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False, index=True),
        sa.Column("rule", sa.String(40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False),
        sa.Column("hash", sa.String(64), nullable=False),
    )
    op.create_table(
        "hidden_items",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("conversation_id", sa.String(32), nullable=False, index=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("label", sa.String(30), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("unhidden", sa.Boolean(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    for table in ("hidden_items", "audit_log", "approvals", "trust_state"):
        op.drop_table(table)
