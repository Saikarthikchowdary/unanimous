"""M4: background jobs, their attempts, paused kinds, schedules, notifications, uploads,
and change counters for caching (table_versions, kept up to date by triggers).

Only new tables and triggers: no existing data changes, so going back (downgrade) just removes them.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import COUNTED_TABLES, UTCDateTime

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("run_at", UTCDateTime(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("started_at", UTCDateTime()),
        sa.Column("finished_at", UTCDateTime()),
        sa.Column("lease_owner", sa.String(80)),
        sa.Column("lease_until", UTCDateTime()),
        sa.Column("dedupe_key", sa.String(200)),
        sa.Column("schedule_id", sa.String(32)),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False),
        sa.Column("progress", sa.JSON()),
        sa.Column("checkpoint", sa.JSON()),
        sa.Column("result", sa.JSON()),
        sa.Column("last_error", sa.Text()),
        sa.Column("note", sa.Text()),
    )
    op.create_index("ix_jobs_kind", "jobs", ["kind"])
    op.create_index("ix_jobs_schedule_id", "jobs", ["schedule_id"])
    op.create_index("ix_jobs_claim", "jobs", ["status", "priority", "run_at"])
    op.create_index("ux_jobs_dedupe_active", "jobs", ["dedupe_key"], unique=True,
                    sqlite_where=sa.text("status IN ('queued', 'running')"))

    op.create_table(
        "job_attempts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("started_at", UTCDateTime(), nullable=False),
        sa.Column("finished_at", UTCDateTime()),
        sa.Column("outcome", sa.String(20)),
        sa.Column("error", sa.Text()),
        sa.Column("duration_ms", sa.Float()),
    )
    op.create_index("ix_job_attempts_job_id", "job_attempts", ["job_id"])

    op.create_table(
        "job_kinds",
        sa.Column("kind", sa.String(50), primary_key=True),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("changed_at", UTCDateTime(), nullable=False),
    )

    op.create_table(
        "schedules",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("kind", sa.String(50), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("start_local", sa.String(16), nullable=False),
        sa.Column("timezone", sa.String(64)),
        sa.Column("rule", sa.String(500)),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("next_run_at", UTCDateTime()),
        sa.Column("zone_used", sa.String(64)),
        sa.Column("last_run_at", UTCDateTime()),
        sa.Column("last_occurrence", sa.String(16)),
        sa.Column("fired_count", sa.Integer(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_schedules_kind", "schedules", ["kind"])
    op.create_index("ix_schedules_next_run_at", "schedules", ["next_run_at"])

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("due_at", UTCDateTime()),
        sa.Column("late_seconds", sa.Integer()),
        sa.Column("schedule_id", sa.String(32)),
        sa.Column("job_id", sa.Integer()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("read_at", UTCDateTime()),
    )
    op.create_index("ix_notifications_kind", "notifications", ["kind"])
    op.create_index("ix_notifications_schedule_id", "notifications", ["schedule_id"])
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"])

    op.create_table(
        "uploads",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("received", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64)),
        sa.Column("workspace", sa.String(40), nullable=False),
        sa.Column("folder", sa.String(500), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("detected", sa.String(30)),
        sa.Column("reason", sa.Text()),
        sa.Column("notes", sa.JSON(), nullable=False),
        sa.Column("stored_path", sa.String(1000)),
        sa.Column("job_id", sa.Integer()),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("expires_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_uploads_expires_at", "uploads", ["expires_at"])


    # Change counters: every insert, update or delete in a counted table adds one to its counter.
    # The cache compares counters instead of timestamps: Windows' clock can give two saves the same
    # time, and a frozen test clock always does (gap log G57).
    op.create_table(
        "table_versions",
        sa.Column("name", sa.String(50), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    for table in COUNTED_TABLES:
        op.execute(f"INSERT INTO table_versions (name, version) VALUES ('{table}', 0)")
        for action in ("INSERT", "UPDATE", "DELETE"):
            op.execute(f"CREATE TRIGGER count_{table}_{action.lower()} AFTER {action} ON {table} "
                       f"BEGIN UPDATE table_versions SET version = version + 1 WHERE name = '{table}'; END")


def downgrade() -> None:
    for table in COUNTED_TABLES:
        for action in ("insert", "update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS count_{table}_{action}")
    for table in ("table_versions", "uploads", "notifications", "schedules", "job_kinds", "job_attempts", "jobs"):
        op.drop_table(table)
