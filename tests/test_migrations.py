import sqlite3

from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine

from assistant.storage import migrate
from assistant.storage.models import Base


def raw(db_path):
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    return connection


def test_new_database_is_created_at_the_latest_version(tmp_path):
    db = tmp_path / "a.db"
    backup = migrate.upgrade(db, tmp_path / "backups")
    assert backup is None                                    # nothing to back up yet
    assert migrate.current_revision(db) == migrate.head_revision() == "0007"


def test_migrated_schema_matches_the_models(tmp_path):
    db = tmp_path / "a.db"
    migrate.upgrade(db, tmp_path / "backups")
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={
            "include_object": lambda obj, name, type_, *rest: not (type_ == "table" and name.startswith(("search_index", "kb_fts")))
        })
        differences = compare_metadata(context, Base.metadata)
    engine.dispose()
    assert differences == []


def test_upgrade_downgrade_upgrade_round_trip(tmp_path):
    db = tmp_path / "a.db"
    migrate.upgrade(db, tmp_path / "backups")
    migrate.downgrade(db, tmp_path / "backups", "0001")
    assert migrate.current_revision(db) == "0001"
    migrate.downgrade(db, tmp_path / "backups", "base")
    assert migrate.current_revision(db) is None
    migrate.upgrade(db, tmp_path / "backups")
    assert migrate.current_revision(db) == migrate.head_revision()


def test_old_database_keeps_its_data_and_gets_converted(tmp_path):
    """Marcus upgrades without reading release notes: yesterday's data must still be there."""
    db = tmp_path / "a.db"
    migrate.upgrade(db, tmp_path / "backups", "0001")
    with raw(db) as conn:
        conn.execute("INSERT INTO projects VALUES ('p1', 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00', NULL, 'Alpha', '')")
        conn.execute("INSERT INTO tasks VALUES ('t1', 1, '2026-01-02 00:00:00', '2026-01-10 09:30:00', NULL, 'p1', "
                     "'Send charter', '', 'done', 'normal', NULL)")
        conn.execute("INSERT INTO tasks VALUES ('t2', 1, '2026-01-02 00:00:00', '2026-01-03 00:00:00', NULL, 'p1', "
                     "'Open task', '', 'todo', 'normal', NULL)")

    backup = migrate.upgrade(db, tmp_path / "backups")

    with raw(db) as conn:
        rows = {r["id"]: r for r in conn.execute("SELECT id, project_id, completed_at FROM tasks")}
    assert rows["t1"]["completed_at"] == "2026-01-10 09:30:00"     # filled in from the last update
    assert rows["t2"]["completed_at"] is None
    assert rows["t1"]["project_id"] == "p1"                          # links survived the table rebuild
    assert backup is not None and backup.exists()                    # a copy was taken first
    with raw(backup) as conn:
        assert conn.execute("SELECT count(*) FROM tasks").fetchone()[0] == 2


def test_downgrade_always_makes_a_backup(tmp_path):
    db = tmp_path / "a.db"
    migrate.upgrade(db, tmp_path / "backups")
    backup = migrate.downgrade(db, tmp_path / "backups", "0001")
    assert backup.exists() and "before-downgrade-to-0001" in backup.name


def test_events_from_before_m3_get_no_exceptions(tmp_path):
    db = tmp_path / "a.db"
    migrate.upgrade(db, tmp_path / "backups", "0002")
    with raw(db) as conn:
        conn.execute("INSERT INTO events (id, version, created_at, updated_at, project_id, title, start_at, end_at, "
                     "timezone, location, recurrence) VALUES ('e1', 1, '2026-01-01 00:00:00', '2026-01-01 00:00:00', "
                     "NULL, 'Standup', '2026-03-02 04:00:00', '2026-03-02 04:15:00', 'Asia/Kolkata', '', NULL)")
    migrate.upgrade(db, tmp_path / "backups")
    with raw(db) as conn:
        assert conn.execute("SELECT exceptions FROM events WHERE id = 'e1'").fetchone()[0] == "{}"
    migrate.downgrade(db, tmp_path / "backups", "0002")                 # and back again keeps the event
    with raw(db) as conn:
        assert conn.execute("SELECT title FROM events WHERE id = 'e1'").fetchone()[0] == "Standup"
