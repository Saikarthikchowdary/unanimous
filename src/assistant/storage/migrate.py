"""Run schema migrations safely: back up first, foreign keys off while tables are rebuilt, check after."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine

from assistant import observability

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class MigrationError(RuntimeError):
    pass


def _config(db_path: Path) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{Path(db_path).as_posix()}")
    return config


def head_revision() -> str:
    return ScriptDirectory.from_config(_config(Path("unused.db"))).get_current_head()


def current_revision(db_path: Path) -> str | None:
    if not Path(db_path).exists():
        return None
    engine = create_engine(f"sqlite:///{Path(db_path).as_posix()}")
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def backup_database(db_path: Path, backups_dir: Path, label: str) -> Path:
    """Copy the database using SQLite's own backup API (safe even while it is in use)."""
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    target = backups_dir / f"assistant-{stamp}-{label}.db"
    counter = 1
    while target.exists():                       # two backups in the same second: never overwrite
        target = backups_dir / f"assistant-{stamp}-{label}-{counter}.db"
        counter += 1
    source = sqlite3.connect(db_path)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return target


def _run(db_path: Path, action, target: str) -> None:
    engine = create_engine(f"sqlite:///{Path(db_path).as_posix()}")
    try:
        with engine.connect() as conn:
            # SQLite rebuilds a table to alter it. With foreign keys ON, dropping the old copy
            # would fire ON DELETE CASCADE and silently delete linked rows. So: OFF during the
            # migration, then check every link afterwards.
            conn.exec_driver_sql("PRAGMA foreign_keys = OFF")
            config = _config(db_path)
            config.attributes["connection"] = conn
            action(config, target)
            conn.commit()
            problems = conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise MigrationError(f"Migration left {len(problems)} broken links, restore the backup")
    finally:
        engine.dispose()


def upgrade(db_path: Path, backups_dir: Path, target: str = "head") -> Path | None:
    """Bring the database up to date. Returns the backup made, if any."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)     # first run: data folder may not exist yet
    current = current_revision(db_path)
    wanted = head_revision() if target == "head" else target
    if current == wanted:
        return None
    backup = None
    if Path(db_path).exists() and current is not None:
        backup = backup_database(db_path, backups_dir, f"before-{wanted}")
    with observability.track("db.upgrade", from_revision=current, to_revision=wanted,
                             backup=backup.name if backup else None):
        _run(db_path, command.upgrade, target)
    return backup


def downgrade(db_path: Path, backups_dir: Path, target: str) -> Path:
    """Go back to an earlier schema. Always backs up first: downgrades can drop columns."""
    current = current_revision(db_path)
    backup = backup_database(db_path, backups_dir, f"before-downgrade-to-{target}")
    with observability.track("db.downgrade", from_revision=current, to_revision=target, backup=backup.name):
        _run(db_path, command.downgrade, target)
    return backup
