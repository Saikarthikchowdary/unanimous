"""The SQLite connection: safety settings and one transaction per unit of work."""

from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session


def _sqlite_pragmas(dbapi_connection, _record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys = ON")       # enforce the linking rules (off by default in SQLite!)
    cursor.execute("PRAGMA journal_mode = WAL")      # readers don't block the writer; crash-safe log
    cursor.execute("PRAGMA synchronous = FULL")      # wait until data is really on disk
    cursor.execute("PRAGMA busy_timeout = 5000")     # if another writer is busy, wait up to 5 s
    cursor.close()


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.url = f"sqlite:///{self.path.as_posix()}"
        self.engine = create_engine(self.url)
        event.listen(self.engine, "connect", _sqlite_pragmas)

    @contextmanager
    def session(self):
        """One transaction: commit if the block finishes, roll back everything if it fails."""
        session = Session(self.engine, expire_on_commit=False)
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def close(self) -> None:
        self.engine.dispose()
