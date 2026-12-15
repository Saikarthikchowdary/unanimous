# M2 Design note — Data layer

## What was built and why

| Requirement | Where | Decision |
|---|---|---|
| Lasting SQLite storage for tasks, events, notes, conversations, workflows, memory | `storage/models.py`, `storage/db.py` | One file `data/assistant.db`; WAL + `synchronous=FULL` + foreign keys ON + busy timeout; every operation is one transaction |
| Safe schema changes, with going back | `storage/migrate.py`, `storage/migrations/` | Alembic; auto-upgrade at start-up after a backup (SQLite backup API); every migration has `downgrade()`; foreign keys OFF during the migration, `foreign_key_check` after |
| Data-access layer that hides storage | `storage/repository.py`, `storage/__init__.py` (`DataStore`) | One repository per kind; plain dicts in and out; no session or row ever leaves the package |
| Documented linking rules | this note + `ProjectRepository`/`ConversationRepository` hooks + `ondelete` in the schema | see below |
| Full-text search across notes, tasks and messages | `storage/search.py` | FTS5 `unicode61 remove_diacritics 2`; updated in the same transaction as the write; user text quoted |
| Change history with restore | `record_history` table, `history()`, `restore_version()` | full snapshot per version; a restore is a new version (so it can be undone) |
| Two writers on one record | `version_id_col`, `update(..., expected_version)` | field-level merge, same-field conflict, compare-and-set at save time |
| Retention, explainable in plain terms | `storage/retention.py` | two stages (trash, then purge), preview + "expiring soon", recorded in observability |
| Tests never touch real data | `tests/conftest.py` `store` fixture | every test gets a migrated DB in a temp folder |

Stretch goals done: soft deletion with undelete; migration 0002 converts existing data; a preview of what is about to expire.

## Linking rules (what disappears with what)

| You delete… | Goes to the trash with it | Kept | When the trash is emptied (purge) |
|---|---|---|---|
| a **project** | its tasks (and they come back if you undo) | its notes and events, still linked | tasks are deleted for good; notes/events stay but lose the project link |
| a **conversation** | its messages (hidden from search) | memories learnt from it | messages are deleted; memories stay, `conversation_id` becomes empty |
| a **task / note / event / workflow / memory** | nothing else | everything else | its history is deleted with it |

Why: tasks belong *to* a project, so they go with it. Notes are the user's own writing and events
are on a shared calendar, so a project clean-up must not destroy them. Memories are facts about the
user; M7/M8 decide when a fact must be forgotten together with its source.

## The conflict rule (two writers)

Every record has a `version`. Writers send the version they started from.
* Nobody changed it since: save.
* Others changed **different** fields: keep both (field-level merge), compared against the history snapshot of the version the writer started from.
* Others changed **the same** field to a different value: `ConflictError` listing the fields and the current version; nothing is saved.
* Someone saved in the split second between our read and our write: the database's `UPDATE … WHERE version = ?` matches nothing, and we raise a conflict instead of overwriting.

Why not "last write wins"? It silently throws away one person's edit. Why not lock records? Locks
held by a background job or a forgotten browser tab would block the user. Merging different fields
covers the common case (a job tags a note while the user edits its title) without losing anything.

## Retention rules (shown to users by `assistant retention rules`)

1. Finished/cancelled tasks → trash `retention_days` after finishing. 2. Untouched, unpinned conversations → trash after `retention_days`.
3. Notes, events, projects, workflows, memories stay until deleted. 4. Trash → gone after `trash_days`.
5. History older than `retention_days` is pruned, always keeping each record's newest entry. 6. Run folders older than `retention_days` are removed.

## Alternatives rejected

* **`Base.metadata.create_all()`** instead of migrations: cannot change an existing database or go back.
* **Async SQLAlchemy:** SQLite has one writer anyway; async adds complexity with no gain for one user.
* **Returning ORM objects:** callers could trigger lazy queries after the session closed (N+1 / detached errors).
* **FTS triggers in SQL:** harder to read; soft-delete rules (hide from search) are easier to express in Python next to the delete.
* **Diff-based history (store only changes):** smaller, but restoring needs replaying every diff; full snapshots are simple and the data is small.

## Known limits

* SQLite allows one writer at a time; others wait up to 5 s (`busy_timeout`) and then fail with a clear error.
* Alembic DDL on SQLite is not one big transaction; the automatic backup is the safety net.
* Merging needs the history snapshot of the starting version; if retention pruned it, the writer must reload.
* Seed data is not loaded yet (formats not available on this machine, see G7).
