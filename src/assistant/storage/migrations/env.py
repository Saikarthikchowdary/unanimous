"""Alembic environment: how migrations connect to the database."""

from alembic import context
from sqlalchemy import create_engine

from assistant.storage.models import Base

config = context.config
target_metadata = Base.metadata


def _ignore_search_tables(obj, name, type_, reflected, compare_to):
    # The FTS5 search index (and SQLite's hidden helper tables for it) is managed by hand.
    return not (type_ == "table" and name.startswith(("search_index", "kb_fts")))


def _run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,              # SQLite can't ALTER much; batch mode rebuilds the table safely
        include_object=_ignore_search_tables,
    )
    with context.begin_transaction():
        context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    _run(connection)                       # called from assistant.storage.migrate (normal path)
else:
    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    with engine.connect() as conn:         # called from the `alembic` command line (developers)
        conn.exec_driver_sql("PRAGMA foreign_keys = OFF")
        _run(conn)
        conn.commit()
