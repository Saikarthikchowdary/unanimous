"""M3: one-off changes to repeating events, idempotency keys, hook delivery log.

* events.exceptions: existing events get an empty object ({}), meaning "no exceptions".
* idempotency_keys:  remembers the answer to a write that carried an Idempotency-Key.
* hook_deliveries:   what each local script was told, and whether it worked.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import UTCDateTime

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("exceptions", sa.JSON(), nullable=False, server_default="{}"))

    op.create_table(
        "idempotency_keys",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("status_code", sa.Integer()),
        sa.Column("response", sa.JSON()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_idempotency_keys_created_at", "idempotency_keys", ["created_at"])

    op.create_table(
        "hook_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("hook", sa.String(40), nullable=False),
        sa.Column("event", sa.String(50), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("exit_code", sa.Integer()),
        sa.Column("error", sa.Text()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("finished_at", UTCDateTime()),
    )
    op.create_index("ix_hook_deliveries_hook", "hook_deliveries", ["hook"])
    op.create_index("ix_hook_deliveries_created_at", "hook_deliveries", ["created_at"])


def downgrade() -> None:
    op.drop_table("hook_deliveries")
    op.drop_table("idempotency_keys")
    with op.batch_alter_table("events") as batch:
        batch.drop_column("exceptions")
