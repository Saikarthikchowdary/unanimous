# M2 Plan — Data layer

## What M2 must give later milestones
One SQLite database for everything the assistant remembers, a data-access layer (`DataStore`) that
hides SQL, schema migrations, search, change history with restore, a conflict rule and retention rules.

## Decisions
1. **SQLAlchemy 2.0 ORM (sync) + Alembic.** One file `data/assistant.db`. WAL journal, `synchronous=FULL`,
   foreign keys ON, 5 s busy timeout. Every write is one transaction: all of it happens or none of it.
2. **Migrations run automatically at start-up**, after copying the database to `data/backups/`.
   Every migration has a `downgrade()`. Migration 0002 converts existing data (backfills `completed_at`).
3. **Repositories return plain dictionaries**, never ORM objects, so callers cannot trigger hidden queries
   and do not need to know SQLAlchemy exists.
4. **Linking rules** (see `docs/m2-design.md`): deleting goes to the trash first. A project takes its tasks
   with it; notes and events are kept (unlinked only when the project is purged). A conversation takes its messages.
5. **History:** every create/update/delete/restore writes a full snapshot with a version number.
   Restoring an old version is itself a new version, so a restore can be undone.
6. **Two writers:** each record has a `version`. A writer sends the version it started from.
   If someone else changed *different* fields meanwhile, the changes are merged. If they changed the
   *same* field, the second writer gets a conflict naming the fields. The database also refuses a save
   if the version changed between read and write (compare-and-set), so nothing is lost silently.
7. **Search:** one FTS5 index over notes, tasks and messages (`unicode61 remove_diacritics 2`:
   works for Hindi, and "cafe" finds "café"). User text is quoted so it can never break the query.
8. **Retention, in plain words:** finished tasks and untouched conversations go to the trash after
   `retention_days`; the trash is emptied after `trash_days`; notes, events, projects, workflows and
   memories stay until you delete them; pinned items are never touched. A preview shows what will go.

## Risks
- Power loss mid-write → transactions + WAL + synchronous=FULL; test that a failed write leaves nothing behind.
- A migration damaging data → automatic backup first; tests run upgrade → downgrade → upgrade.
- Models and migrations drifting apart → a test compares the migrated schema with the models.
- Search query syntax errors from user text (quotes, `AND`, `*`) → every word is quoted.
- Concurrent writes losing data → version check + merge/conflict rule + tests with two writers.

## Assumptions
- One user, one process writing at a time most of the time (SQLite allows one writer at once).
- Messages are append-only (not edited), so they need no history.
- Seed data formats are unknown on this machine; the seed loader (`assistant seed import`) accepts common field spellings and reports anything it cannot read (see docs/seed-tests.md).

## Done when
- `pytest` creates databases only in temp folders; all tests pass.
- Upgrade/downgrade/upgrade works; a database from migration 0001 with data upgrades and keeps it.
- Notes can be found by search, edited, restored to an older version; the merge/conflict tests pass.
- Retention preview and apply behave as the plain-language rules say, and are recorded in observability.

## Seed items used
Chosen from the Seed Data Guide's M2 row; tests in `tests/seed/test_m2_seed.py` (see `docs/seed-tests.md`).
| Seed item | Situation | Expected behaviour (decided before testing) |
|---|---|---|
| `notes/notes.json`, `conversations/*.json` | "I wrote something useful months ago" | everything imported, found by search, an old wording can be restored |
| `tasks/tasks.json` + `tasks/old-todo-export.csv` | tasks from two tools | the old export adds no duplicates of known tasks |
| a seed task | a job and the user edit it at once | different fields merge, the same field is a conflict |
| `calendar/events.json` | times across zones and midnight | every event ends after it starts and is stored in UTC |
| the whole import | re-running an import | importing twice creates nothing new |
