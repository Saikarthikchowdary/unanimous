"""Full-text search over notes, tasks and messages, using SQLite's FTS5 index."""

from sqlalchemy import text
from sqlalchemy.orm import Session

SEARCHABLE_KINDS = ("note", "task", "message")


def index_record(session: Session, kind: str, record_id: str, title: str, body: str) -> None:
    """Add or replace one record in the index (same transaction as the write itself)."""
    remove_record(session, kind, record_id)
    session.execute(
        text("INSERT INTO search_index (entity_type, entity_id, title, body) VALUES (:k, :i, :t, :b)"),
        {"k": kind, "i": record_id, "t": title or "", "b": body or ""},
    )


def remove_record(session: Session, kind: str, record_id: str) -> None:
    session.execute(
        text("DELETE FROM search_index WHERE entity_type = :k AND entity_id = :i"),
        {"k": kind, "i": record_id},
    )


def to_match_query(user_text: str) -> str:
    """Turn what the user typed into a safe FTS5 query.

    Every word is wrapped in double quotes, so characters like  " * AND OR NEAR ( )  are treated
    as plain text and can never cause a syntax error. A trailing * makes each word a prefix
    search, so "reserv" finds "reservation".
    """
    words = [w.replace('"', '""') for w in user_text.split()]
    return " ".join(f'"{w}"*' for w in words if w)


def search(session: Session, user_text: str, kinds=None, limit: int = 20) -> list[dict]:
    query = to_match_query(user_text)
    if not query:
        return []
    kinds = [k for k in (kinds or SEARCHABLE_KINDS) if k in SEARCHABLE_KINDS]
    placeholders = ", ".join(f":kind{i}" for i in range(len(kinds)))
    params = {f"kind{i}": k for i, k in enumerate(kinds)}
    rows = session.execute(
        text(
            "SELECT entity_type, entity_id, title, "
            "snippet(search_index, 3, '[', ']', '...', 12) AS snippet, "
            "bm25(search_index, 0.0, 0.0, 5.0, 1.0) AS score "      # a title match counts 5x a body match
            "FROM search_index "
            f"WHERE search_index MATCH :q AND entity_type IN ({placeholders}) "
            "ORDER BY score LIMIT :limit"
        ),
        {"q": query, "limit": limit, **params},
    )
    return [
        {"kind": r.entity_type, "id": r.entity_id, "title": r.title, "snippet": r.snippet,
         "score": round(-r.score, 4)}                                  # bm25: lower is better; flip it
        for r in rows
    ]
