"""Add tasks.completed_at and fill it in for tasks that are already done.

This is a schema change *and* a data change: existing finished tasks get a completion
time so retention ("finished tasks go to the trash after N days") can work on old data too.
We do not know exactly when an old task was finished, so we use its last update time,
which is the closest honest guess.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import UTCDateTime

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.add_column(sa.Column("completed_at", UTCDateTime(), nullable=True))
    op.execute("UPDATE tasks SET completed_at = updated_at WHERE status = 'done' AND completed_at IS NULL")


def downgrade() -> None:
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("completed_at")
