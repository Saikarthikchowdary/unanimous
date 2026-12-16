"""The knowledge store (M6): sources, documents, passages (chunks) with their vectors, the keyword
index over passages, contradictions and quality-score runs.

Crash safety: one document = one transaction. Its old passages, keyword rows and vectors are
replaced together with the document row, so after a crash a document is either fully the old
version or fully the new one - never half of each.

Boundary: every search takes the list of workspaces the asking assistant may reach and filters
INSIDE the SQL query, so a passage from anywhere else is never even loaded.
"""

from datetime import datetime

import numpy as np
from sqlalchemy import delete, func, select, text, update

from assistant.domain import utc_now
from assistant.storage.errors import DataValidationError, NotFoundError
from assistant.storage.models import (
    KnowledgeChunk, KnowledgeConflict, KnowledgeDocument, KnowledgeEvalRun, KnowledgeSource, KnowledgeState,
)

# Common words that say nothing about the subject: left out of keyword questions.
STOP_WORDS = set("""a an and are as at be but by can could did do does for from had has have how i if in into
is it its me my of on or our so than that the their them then there these they this to was we were what when
where which who whom why will with would you your about after before during per vs""".split())


def _as_dict(row) -> dict:
    return {c.key: getattr(row, c.key) for c in row.__table__.columns}


def keyword_query(question: str) -> str:
    """A question as an FTS5 query: each meaningful word quoted (so no character can break the query),
    as a prefix, joined with OR - BM25 then ranks passages that contain more (and rarer) words higher."""
    words, seen = [], set()
    for raw in question.replace("'", " ").split():
        word = "".join(ch for ch in raw if ch.isalnum() or ch in "-_.").strip("-_.").lower()
        if len(word) < 2 or word in STOP_WORDS or word in seen:
            continue
        seen.add(word)
        words.append('"' + word.replace('"', '""') + '"*')
    return " OR ".join(words)


def vector_bytes(vector) -> bytes:
    return np.asarray(vector, dtype=np.float32).tobytes()


class KnowledgeStore:
    def __init__(self, db):
        self.db = db
        self._matrix_cache: dict = {}

    # ---------------- generation (goes up on every change: caches compare it) ----------------

    def generation(self) -> int:
        with self.db.session() as session:
            row = session.get(KnowledgeState, "generation")
            return int(row.value["n"]) if row else 0

    @staticmethod
    def _bump(session) -> None:
        row = session.get(KnowledgeState, "generation")
        if row is None:
            session.add(KnowledgeState(key="generation", value={"n": 1}))
        else:
            row.value = {"n": int(row.value["n"]) + 1}

    def get_state(self, key: str) -> dict | None:
        with self.db.session() as session:
            row = session.get(KnowledgeState, key)
            return dict(row.value) if row else None

    def set_state(self, key: str, value: dict) -> None:
        with self.db.session() as session:
            row = session.get(KnowledgeState, key)
            if row is None:
                session.add(KnowledgeState(key=key, value=value))
            else:
                row.value = value

    # ---------------- sources ----------------

    def add_source(self, name: str, workspace: str, path: str, exclude: list[str]) -> dict:
        with self.db.session() as session:
            if session.get(KnowledgeSource, name) is not None:
                raise DataValidationError(f"a source named {name!r} already exists")
            now = utc_now()
            row = KnowledgeSource(name=name, workspace=workspace, path=path, exclude=list(exclude),
                                  created_at=now, updated_at=now)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def update_source(self, name: str, **values) -> dict:
        with self.db.session() as session:
            row = session.get(KnowledgeSource, name)
            if row is None:
                raise NotFoundError("knowledge source", name)
            for key, value in values.items():
                setattr(row, key, value)
            row.updated_at = utc_now()
            return _as_dict(row)

    def source(self, name: str) -> dict:
        with self.db.session() as session:
            row = session.get(KnowledgeSource, name)
            if row is None:
                raise NotFoundError("knowledge source", name)
            return _as_dict(row)

    def sources(self) -> list[dict]:
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(select(KnowledgeSource).order_by(KnowledgeSource.name))]

    def delete_source(self, name: str) -> int:
        """Forget a source and everything indexed from it (the files themselves are not touched)."""
        with self.db.session() as session:
            if session.get(KnowledgeSource, name) is None:
                raise NotFoundError("knowledge source", name)
            ids = list(session.scalars(select(KnowledgeDocument.id).where(KnowledgeDocument.source == name)))
            for doc_id in ids:
                self._delete_document(session, doc_id)
            session.execute(delete(KnowledgeSource).where(KnowledgeSource.name == name))
            self._bump(session)
            return len(ids)

    # ---------------- documents ----------------

    def documents(self, source: str | None = None, status: str | None = None,
                  workspaces: list[str] | None = None) -> list[dict]:
        query = select(KnowledgeDocument).order_by(KnowledgeDocument.workspace, KnowledgeDocument.path)
        if source is not None:
            query = query.where(KnowledgeDocument.source == source)
        if status is not None:
            query = query.where(KnowledgeDocument.status == status)
        if workspaces is not None:
            query = query.where(KnowledgeDocument.workspace.in_(workspaces))
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    def document(self, doc_id: str) -> dict:
        with self.db.session() as session:
            row = session.get(KnowledgeDocument, doc_id)
            if row is None:
                raise NotFoundError("document", doc_id)
            return _as_dict(row)

    def chunks_of(self, doc_id: str) -> list[dict]:
        with self.db.session() as session:
            rows = session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id)
                                   .order_by(KnowledgeChunk.ordinal))
            return [{k: v for k, v in _as_dict(r).items() if k != "embedding"} for r in rows]

    def find_by_hash(self, file_hash: str, workspaces: list[str], not_id: str | None = None) -> dict | None:
        """An already indexed document with exactly these bytes (a copy, or the same file moved)."""
        with self.db.session() as session:
            query = (select(KnowledgeDocument).where(KnowledgeDocument.file_hash == file_hash,
                                                     KnowledgeDocument.workspace.in_(workspaces),
                                                     KnowledgeDocument.status == "indexed")
                     .order_by(KnowledgeDocument.indexed_at))
            if not_id:
                query = query.where(KnowledgeDocument.id != not_id)
            row = session.scalars(query).first()
            return _as_dict(row) if row else None

    def _delete_document(self, session, doc_id: str) -> None:
        chunk_ids = list(session.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == doc_id)))
        self._delete_fts(session, chunk_ids)
        session.execute(delete(KnowledgeDocument).where(KnowledgeDocument.id == doc_id))   # chunks: cascade
        # Copies of this document lose their original: read them again on the next run.
        session.execute(update(KnowledgeDocument).where(KnowledgeDocument.duplicate_of == doc_id)
                        .values(duplicate_of=None, status="pending", file_hash=None, mtime_ns=0))

    @staticmethod
    def _delete_fts(session, chunk_ids: list[int]) -> None:
        for start in range(0, len(chunk_ids), 500):
            part = chunk_ids[start:start + 500]
            marks = ", ".join(str(int(i)) for i in part)
            session.execute(text(f"DELETE FROM kb_fts WHERE chunk_id IN ({marks})"))

    def remove_document(self, doc_id: str) -> None:
        with self.db.session() as session:
            self._delete_document(session, doc_id)
            self._bump(session)

    def save_document(self, values: dict, chunks: list[dict]) -> dict:
        """Write a document and ALL its passages in one transaction (replacing what was there)."""
        with self.db.session() as session:
            existing = session.scalars(select(KnowledgeDocument).where(
                KnowledgeDocument.workspace == values["workspace"], KnowledgeDocument.path == values["path"])).first()
            if existing is not None:
                old_ids = list(session.scalars(select(KnowledgeChunk.id)
                                               .where(KnowledgeChunk.document_id == existing.id)))
                self._delete_fts(session, old_ids)
                session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == existing.id))
                if existing.file_hash and existing.file_hash != values.get("file_hash"):
                    # its content changed: copies of the old content must be read on their own again
                    session.execute(update(KnowledgeDocument).where(KnowledgeDocument.duplicate_of == existing.id)
                                    .values(duplicate_of=None, status="pending", file_hash=None, mtime_ns=0))
                row = existing
                for key, value in values.items():
                    setattr(row, key, value)
            else:
                row = KnowledgeDocument(**values)
                session.add(row)
            row.chunk_count = len(chunks)
            row.indexed_at = utc_now()
            session.flush()
            for ordinal, chunk in enumerate(chunks):
                item = KnowledgeChunk(document_id=row.id, ordinal=ordinal, location=chunk["location"],
                                      text=chunk["text"], text_hash=chunk["text_hash"],
                                      embedding=chunk["embedding"], dims=chunk["dims"], model=chunk["model"])
                session.add(item)
                session.flush()
                session.execute(text("INSERT INTO kb_fts (chunk_id, title, body) VALUES (:i, :t, :b)"),
                                {"i": item.id, "t": row.title, "b": chunk["text"]})
            self._bump(session)
            return _as_dict(row)

    def move_document(self, doc_id: str, new_path: str, title: str, mtime_ns: int, size: int) -> dict:
        """A file that was renamed or moved, with the same bytes: only its path changes (no re-reading)."""
        with self.db.session() as session:
            row = session.get(KnowledgeDocument, doc_id)
            if row is None:
                raise NotFoundError("document", doc_id)
            row.path, row.title, row.mtime_ns, row.size = new_path, title, mtime_ns, size
            chunk_ids = list(session.scalars(select(KnowledgeChunk.id).where(KnowledgeChunk.document_id == doc_id)))
            for chunk_id in chunk_ids:
                session.execute(text("UPDATE kb_fts SET title = :t WHERE chunk_id = :i"), {"t": title, "i": chunk_id})
            self._bump(session)
            return _as_dict(row)

    def touch_document(self, doc_id: str, mtime_ns: int, size: int, **values) -> None:
        """The file's time changed but its bytes did not: remember the new time, nothing else."""
        with self.db.session() as session:
            row = session.get(KnowledgeDocument, doc_id)
            if row is not None:
                row.mtime_ns, row.size = mtime_ns, size
                for key, value in values.items():
                    setattr(row, key, value)
                self._bump(session)

    # ---------------- searching (always limited to the workspaces the assistant may reach) ----------------

    def keyword_search(self, question: str, workspaces: list[str], limit: int) -> list[tuple[int, float]]:
        query = keyword_query(question)
        if not query or not workspaces:
            return []
        marks = ", ".join(f":w{i}" for i in range(len(workspaces)))
        params = {f"w{i}": w for i, w in enumerate(workspaces)}
        sql = text(
            "SELECT f.chunk_id AS chunk_id, bm25(kb_fts, 0.0, 2.0, 1.0) AS score "
            "FROM kb_fts f JOIN kb_chunks c ON c.id = f.chunk_id JOIN kb_documents d ON d.id = c.document_id "
            f"WHERE kb_fts MATCH :q AND d.status = 'indexed' AND d.workspace IN ({marks}) "
            "ORDER BY score LIMIT :limit")
        with self.db.session() as session:
            rows = session.execute(sql, {"q": query, "limit": limit, **params}).all()
        return [(int(r.chunk_id), round(-float(r.score), 4)) for r in rows]     # bm25: lower is better

    def vectors(self, workspaces: list[str], model: str) -> tuple[np.ndarray, np.ndarray]:
        """(chunk ids, matrix of their vectors) for the workspaces, cached until the index changes."""
        key = (tuple(sorted(workspaces)), model, self.generation())
        cached = self._matrix_cache.get(key)
        if cached is not None:
            return cached
        query = (select(KnowledgeChunk.id, KnowledgeChunk.embedding)
                 .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
                 .where(KnowledgeDocument.status == "indexed", KnowledgeDocument.workspace.in_(workspaces),
                        KnowledgeChunk.model == model))
        with self.db.session() as session:
            rows = session.execute(query).all()
        if rows:
            ids = np.array([r.id for r in rows], dtype=np.int64)
            matrix = np.vstack([np.frombuffer(r.embedding, dtype=np.float32) for r in rows])
        else:
            ids, matrix = np.zeros(0, dtype=np.int64), np.zeros((0, 0), dtype=np.float32)
        self._matrix_cache = {key: (ids, matrix)}        # keep only the newest
        return ids, matrix

    def chunks(self, chunk_ids: list[int]) -> dict[int, dict]:
        """Passages with their document (path, title, version, dates) - without vectors."""
        if not chunk_ids:
            return {}
        with self.db.session() as session:
            rows = session.execute(
                select(KnowledgeChunk, KnowledgeDocument)
                .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
                .where(KnowledgeChunk.id.in_([int(i) for i in chunk_ids]))).all()
        found = {}
        for chunk, doc in rows:
            found[chunk.id] = {"chunk_id": chunk.id, "document_id": doc.id, "ordinal": chunk.ordinal,
                               "location": chunk.location, "text": chunk.text, "text_hash": chunk.text_hash,
                               "source": doc.source, "workspace": doc.workspace, "path": doc.path,
                               "title": doc.title, "kind": doc.kind, "version_key": doc.version_key,
                               "version_label": doc.version_label, "mtime_ns": doc.mtime_ns, "size": doc.size,
                               "file_hash": doc.file_hash, "indexed_at": doc.indexed_at}
        return found

    def chunk_vectors(self, chunk_ids: list[int]) -> dict[int, np.ndarray]:
        if not chunk_ids:
            return {}
        with self.db.session() as session:
            rows = session.execute(select(KnowledgeChunk.id, KnowledgeChunk.embedding)
                                   .where(KnowledgeChunk.id.in_([int(i) for i in chunk_ids]))).all()
        return {r.id: np.frombuffer(r.embedding, dtype=np.float32) for r in rows}

    def duplicates_of_texts(self, text_hashes: list[str], workspaces: list[str]) -> dict[str, list[dict]]:
        """For each passage text: every indexed document (in reach) that contains exactly that text."""
        if not text_hashes:
            return {}
        with self.db.session() as session:
            rows = session.execute(
                select(KnowledgeChunk.text_hash, KnowledgeDocument.path, KnowledgeDocument.workspace,
                       KnowledgeChunk.location)
                .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
                .where(KnowledgeChunk.text_hash.in_(text_hashes), KnowledgeDocument.status == "indexed",
                       KnowledgeDocument.workspace.in_(workspaces))).all()
        found: dict[str, list[dict]] = {}
        for row in rows:
            found.setdefault(row.text_hash, []).append({"workspace": row.workspace, "path": row.path,
                                                        "location": row.location})
        return found

    # ---------------- contradictions ----------------

    def replace_conflicts_for(self, chunk_ids: list[int], conflicts: list[dict]) -> None:
        with self.db.session() as session:
            if chunk_ids:
                session.execute(delete(KnowledgeConflict).where(
                    (KnowledgeConflict.chunk_a.in_(chunk_ids)) | (KnowledgeConflict.chunk_b.in_(chunk_ids))))
            for item in conflicts:
                session.add(KnowledgeConflict(**item, found_at=utc_now()))

    def conflicts(self, status: str | None = "open", chunk_ids: list[int] | None = None,
                  workspaces: list[str] | None = None) -> list[dict]:
        query = select(KnowledgeConflict).order_by(KnowledgeConflict.id)
        if status:
            query = query.where(KnowledgeConflict.status == status)
        if chunk_ids is not None:
            query = query.where(KnowledgeConflict.chunk_a.in_(chunk_ids) | KnowledgeConflict.chunk_b.in_(chunk_ids))
        with self.db.session() as session:
            rows = [_as_dict(r) for r in session.scalars(query)]
        if not rows:
            return []
        info = self.chunks(sorted({r["chunk_a"] for r in rows} | {r["chunk_b"] for r in rows}))
        result = []
        for row in rows:
            a, b = info.get(row["chunk_a"]), info.get(row["chunk_b"])
            if a is None or b is None:
                continue
            if workspaces is not None and (a["workspace"] not in workspaces or b["workspace"] not in workspaces):
                continue                    # never tell an assistant about a document it may not reach
            result.append({**row, "a": _place(a), "b": _place(b)})
        return result

    def set_conflict_status(self, conflict_id: int, status: str, note: str = "") -> dict:
        with self.db.session() as session:
            row = session.get(KnowledgeConflict, conflict_id)
            if row is None:
                raise NotFoundError("conflict", str(conflict_id))
            row.status, row.note = status, note
            return _as_dict(row)

    # ---------------- quality-score runs ----------------

    def add_eval_run(self, values: dict) -> dict:
        with self.db.session() as session:
            row = KnowledgeEvalRun(**values)
            session.add(row)
            session.flush()
            return _as_dict(row)

    def eval_runs(self, limit: int = 20, question_set: str | None = None) -> list[dict]:
        query = select(KnowledgeEvalRun).order_by(KnowledgeEvalRun.id.desc()).limit(limit)
        if question_set:
            query = query.where(KnowledgeEvalRun.question_set == question_set)
        with self.db.session() as session:
            return [_as_dict(r) for r in session.scalars(query)]

    # ---------------- state of the index, checking and repairing ----------------

    def status(self) -> dict:
        with self.db.session() as session:
            by_status = dict(session.execute(select(KnowledgeDocument.status, func.count())
                                             .group_by(KnowledgeDocument.status)).all())
            by_source = dict(session.execute(select(KnowledgeDocument.source, func.count())
                                             .group_by(KnowledgeDocument.source)).all())
            chunks = session.scalar(select(func.count()).select_from(KnowledgeChunk)) or 0
            models = dict(session.execute(select(KnowledgeChunk.model, func.count())
                                          .group_by(KnowledgeChunk.model)).all())
            conflicts = session.scalar(select(func.count()).select_from(KnowledgeConflict)
                                       .where(KnowledgeConflict.status == "open")) or 0
        return {"documents_by_status": by_status, "documents_by_source": by_source, "passages": chunks,
                "passages_by_model": models, "open_conflicts": conflicts, "generation": self.generation()}

    def check(self, dims: int | None = None) -> list[dict]:
        """Look for damage. Each problem says what is wrong and how many items it touches."""
        problems = []
        with self.db.session() as session:
            quick = session.execute(text("PRAGMA quick_check")).scalars().all()
            if quick != ["ok"]:
                problems.append({"problem": "database_damaged", "count": len(quick), "detail": "; ".join(quick[:5])})
            try:
                session.execute(text("INSERT INTO kb_fts (kb_fts) VALUES ('integrity-check')"))
            except Exception as exc:                                   # noqa: BLE001 - any failure = damage
                problems.append({"problem": "keyword_index_damaged", "count": 1, "detail": str(exc)[:200]})
                session.rollback()
            missing = session.execute(text(
                "SELECT COUNT(*) FROM kb_chunks c WHERE NOT EXISTS "
                "(SELECT 1 FROM kb_fts f WHERE f.chunk_id = c.id)")).scalar() or 0
            if missing:
                problems.append({"problem": "passages_missing_from_keyword_index", "count": missing})
            orphans = session.execute(text(
                "SELECT COUNT(*) FROM kb_fts f WHERE NOT EXISTS "
                "(SELECT 1 FROM kb_chunks c WHERE c.id = f.chunk_id)")).scalar() or 0
            if orphans:
                problems.append({"problem": "keyword_rows_without_passage", "count": orphans})
            bad_vectors = session.execute(text(
                "SELECT COUNT(*) FROM kb_chunks WHERE length(embedding) != dims * 4 OR dims <= 0")).scalar() or 0
            if bad_vectors:
                problems.append({"problem": "broken_vectors", "count": bad_vectors})
            if dims:
                other = session.execute(text("SELECT COUNT(*) FROM kb_chunks WHERE dims != :d"),
                                        {"d": dims}).scalar() or 0
                if other:
                    problems.append({"problem": "vectors_from_another_model", "count": other})
            wrong_counts = session.execute(text(
                "SELECT COUNT(*) FROM kb_documents d WHERE d.chunk_count != "
                "(SELECT COUNT(*) FROM kb_chunks c WHERE c.document_id = d.id)")).scalar() or 0
            if wrong_counts:
                problems.append({"problem": "documents_with_missing_passages", "count": wrong_counts})
        return problems

    def rebuild_keyword_index(self) -> int:
        """Throw the keyword index away and fill it again from the passages (the passages are the truth)."""
        with self.db.session() as session:
            session.execute(text("DELETE FROM kb_fts"))
            rows = session.execute(text(
                "SELECT c.id, d.title, c.text FROM kb_chunks c JOIN kb_documents d ON d.id = c.document_id")).all()
            for row in rows:
                session.execute(text("INSERT INTO kb_fts (chunk_id, title, body) VALUES (:i, :t, :b)"),
                                {"i": row[0], "t": row[1], "b": row[2]})
            self._bump(session)
            return len(rows)

    def mark_for_reindex(self, doc_ids: list[str] | None = None, *, broken_only: bool = False) -> int:
        """Make the next indexing run read these documents again (all of them when doc_ids is None)."""
        with self.db.session() as session:
            query = update(KnowledgeDocument).values(file_hash=None, mtime_ns=0)
            if doc_ids is not None:
                query = query.where(KnowledgeDocument.id.in_(doc_ids))
            if broken_only:
                broken = select(KnowledgeDocument.id).where(KnowledgeDocument.chunk_count != (
                    select(func.count()).select_from(KnowledgeChunk)
                    .where(KnowledgeChunk.document_id == KnowledgeDocument.id).scalar_subquery()))
                bad_vectors = (select(KnowledgeChunk.document_id)
                               .where(text("length(kb_chunks.embedding) != kb_chunks.dims * 4")))
                query = query.where(KnowledgeDocument.id.in_(broken) | KnowledgeDocument.id.in_(bad_vectors))
            count = session.execute(query).rowcount
            self._bump(session)
            return count

    def wipe(self) -> None:
        """Empty the whole index (sources are kept): the next run reads every file again."""
        with self.db.session() as session:
            session.execute(text("DELETE FROM kb_fts"))
            session.execute(delete(KnowledgeConflict))
            session.execute(delete(KnowledgeChunk))
            session.execute(delete(KnowledgeDocument))
            self._bump(session)


def _place(chunk: dict) -> dict:
    return {"document_id": chunk["document_id"], "workspace": chunk["workspace"], "path": chunk["path"],
            "location": chunk["location"], "version_label": chunk["version_label"],
            "modified": datetime.fromtimestamp(chunk["mtime_ns"] / 1e9).date().isoformat() if chunk["mtime_ns"]
            else None}
