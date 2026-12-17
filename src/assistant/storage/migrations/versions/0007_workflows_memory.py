"""M7: multi-step assistant runs (wf_runs), analysed meetings and the commitments made in them, and
long-term memory: where each fact came from, how sure we are, and what happened to it (merged,
superseded, expired). memory_blocks keeps only fingerprints of facts the user made us forget.

The steps of each run (LangGraph checkpoints) are in data/runs.db, not here (gap log G103).

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import UTCDateTime

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

def memory_columns() -> list:
    return [
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("subject", sa.String(100), nullable=False, server_default=""),
        sa.Column("source_ref", sa.String(300)),
        sa.Column("source_quote", sa.Text(), nullable=False, server_default=""),
        sa.Column("confidence_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("valid_until", UTCDateTime()),
        sa.Column("last_confirmed_at", UTCDateTime()),
        sa.Column("superseded_by", sa.String(32)),
        sa.Column("merged_from", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("flags", sa.JSON(), nullable=False, server_default="[]"),
    ]


def upgrade() -> None:
    with op.batch_alter_table("memories") as batch:
        for column in memory_columns():
            batch.add_column(column)
    # memories saved before M7: what the user (or an assistant on request) said, so fully trusted
    op.execute("UPDATE memories SET confidence_reason = 'you asked to remember it' WHERE confidence_reason = ''")

    op.create_table(
        "wf_runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False, index=True),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("thread_id", sa.String(32), nullable=False, index=True),
        sa.Column("parent_run_id", sa.String(32)),
        sa.Column("from_checkpoint_id", sa.String(64)),
        sa.Column("apply", sa.Boolean(), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("variant", sa.JSON(), nullable=False),
        sa.Column("input", sa.JSON(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("output", sa.JSON()),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.Column("progress", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("error_kind", sa.String(20)),
        sa.Column("job_id", sa.Integer()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("started_at", UTCDateTime()),
        sa.Column("finished_at", UTCDateTime()),
    )
    op.create_table(
        "meetings",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("held_on", sa.String(10), index=True),
        sa.Column("series", sa.String(200), nullable=False, index=True),
        sa.Column("participants", sa.JSON(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("decisions", sa.JSON(), nullable=False),
        sa.Column("topics", sa.JSON(), nullable=False),
        sa.Column("statements", sa.JSON(), nullable=False),
        sa.Column("run_id", sa.String(32)),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "commitments",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("meeting_id", sa.String(32), sa.ForeignKey("meetings.id", ondelete="CASCADE"), nullable=False,
                  index=True),
        sa.Column("series", sa.String(200), nullable=False, index=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("owner", sa.String(200), nullable=False),
        sa.Column("said_by", sa.String(200), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("due_phrase", sa.String(200), nullable=False),
        sa.Column("due_at", UTCDateTime()),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("mine", sa.Boolean(), nullable=False),
        sa.Column("task_id", sa.String(32)),
        sa.Column("owner_history", sa.JSON(), nullable=False),
        sa.Column("seen_in", sa.JSON(), nullable=False),
        sa.Column("closed_in", sa.String(32)),
        sa.Column("closed_quote", sa.Text(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "memory_blocks",
        sa.Column("fingerprint", sa.String(64), primary_key=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    for table in ("memory_blocks", "commitments", "meetings", "wf_runs"):
        op.drop_table(table)
    with op.batch_alter_table("memories") as batch:
        for column in reversed(memory_columns()):
            batch.drop_column(column.name)
