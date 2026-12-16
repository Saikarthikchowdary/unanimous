"""M6: the knowledge store. The folders the user chose to index (sources), every file found in them
(documents, readable or not), their passages with a meaning vector (chunks), a keyword index over
the passages (kb_fts, SQLite FTS5), contradictions found between documents, and every scoring
of retrieval quality (eval runs).

Everything stays in this one SQLite file: the vectors are stored as bytes next to their text.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

from assistant.storage.models import UTCDateTime

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "kb_sources",
        sa.Column("name", sa.String(40), primary_key=True),
        sa.Column("workspace", sa.String(40), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("exclude", sa.JSON(), nullable=False),
        sa.Column("created_at", UTCDateTime(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
        sa.Column("last_indexed_at", UTCDateTime()),
        sa.Column("last_job_id", sa.Integer()),
    )
    op.create_table(
        "kb_documents",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("source", sa.String(40), sa.ForeignKey("kb_sources.name", ondelete="CASCADE"), nullable=False),
        sa.Column("workspace", sa.String(40), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("problem", sa.Text()),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("mtime_ns", sa.Integer(), nullable=False),
        sa.Column("file_hash", sa.String(64)),
        sa.Column("duplicate_of", sa.String(32)),
        sa.Column("version_key", sa.Text(), nullable=False),
        sa.Column("version_label", sa.String(40), nullable=False),
        sa.Column("chunk_count", sa.Integer(), nullable=False),
        sa.Column("settings_used", sa.JSON()),
        sa.Column("indexed_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_kb_documents_source", "kb_documents", ["source"])
    op.create_index("ix_kb_documents_file_hash", "kb_documents", ["file_hash"])
    op.create_index("ux_kb_documents_path", "kb_documents", ["workspace", "path"], unique=True)
    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("document_id", sa.String(32), sa.ForeignKey("kb_documents.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("embedding", sa.LargeBinary(), nullable=False),
        sa.Column("dims", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
    )
    op.create_index("ix_kb_chunks_document_id", "kb_chunks", ["document_id"])
    op.create_index("ix_kb_chunks_text_hash", "kb_chunks", ["text_hash"])
    op.create_table(
        "kb_conflicts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("chunk_a", sa.Integer(), sa.ForeignKey("kb_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_b", sa.Integer(), sa.ForeignKey("kb_chunks.id", ondelete="CASCADE"), nullable=False),
        sa.Column("statement_a", sa.Text(), nullable=False),
        sa.Column("statement_b", sa.Text(), nullable=False),
        sa.Column("values_a", sa.JSON(), nullable=False),
        sa.Column("values_b", sa.JSON(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("found_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_kb_conflicts_chunk_a", "kb_conflicts", ["chunk_a"])
    op.create_index("ix_kb_conflicts_chunk_b", "kb_conflicts", ["chunk_b"])
    op.create_table(
        "kb_eval_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("started_at", UTCDateTime(), nullable=False),
        sa.Column("question_set", sa.Text(), nullable=False),
        sa.Column("question_set_hash", sa.String(20), nullable=False),
        sa.Column("settings_used", sa.JSON(), nullable=False),
        sa.Column("scores", sa.JSON(), nullable=False),
        sa.Column("results", sa.JSON(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
    )
    op.create_index("ix_kb_eval_runs_started_at", "kb_eval_runs", ["started_at"])
    op.create_table(
        "kb_state",
        sa.Column("key", sa.String(50), primary_key=True),
        sa.Column("value", sa.JSON(), nullable=False),
    )
    # Keyword search over passages. unicode61 + remove_diacritics: "cafe" finds "café", Hindi works.
    op.execute(
        "CREATE VIRTUAL TABLE kb_fts USING fts5("
        "chunk_id UNINDEXED, title, body, tokenize = 'unicode61 remove_diacritics 2')"
    )


def downgrade() -> None:
    op.execute("DROP TABLE kb_fts")
    for table in ("kb_state", "kb_eval_runs", "kb_conflicts", "kb_chunks", "kb_documents", "kb_sources"):
        op.drop_table(table)
