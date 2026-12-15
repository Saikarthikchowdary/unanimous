# M3 Design note: Service layer and local API

## What was built and why

| Requirement | Where | Decision |
|---|---|---|
| Service layer for calendar, tasks, notes, files | `services/` (`records.py`, `tasks.py`, `calendar.py`, `notes.py`, `files.py`, `container.py`) | Plain classes, no HTTP. The API, the CLI and (from M5) the agents get the same `Services` object |
| Local HTTP API + docs you can try | `api/` (FastAPI), `/docs`, `/openapi.json` | Our own `/docs` page with no internet access (Swagger UI loads from a CDN, see G31) |
| Consistent, safe errors | `api/errors.py` | `{"error": {code, message, details, request_id}}`; 500 shows nothing internal; 422 never echoes values |
| Single-token access | `api/security.py` | `Authorization: Bearer`, constant-time compare; `serve` refuses without a 16+ character token |
| Access boundary | `boundary.py` | Named workspaces in config.toml; resolve, then `commonpath`; hidden, outside and missing all get one answer |
| Stale updates + safe retries | `api/http.py`, `storage/idempotency.py` | ETag = version, If-Match required (428); M2 merge rule (409 on same field); delete 412; `Idempotency-Key` stored 24 h |
| Recurring events with exceptions, DST | `recurrence.py`, `services/calendar.py` | RRULE on the event's wall clock; exceptions keyed by original local start; RFC 5545 gap/overlap rules |
| Rate and size limits | `api/security.py` | Token bucket per client, 429 + Retry-After; body > `max_request_kb` -> 413 before reading it; both live |
| API versions + phase-out | `api/versions.py` | v2 current, v1 deprecated (Deprecation, Sunset, Link headers); 410 after the sunset date |
| Event hooks for local scripts | `hooks.py`, `storage/hooklog.py` | Commands from config.toml, JSON on stdin, no shell, secrets removed, background thread, every delivery logged |
| Request-level observability | `api/__init__.py` (`observe`) | One `http.request` record per request: run id, ts, duration, route template, status, request id, version |
| API tests with no network | `tests/test_api_*.py` | FastAPI TestClient (in memory) |

Stretch goals done: repeating events appear correctly when the calendar is read (`/events/occurrences`);
clash hints (`clashes` on every saved event, `/events/clashes`); what each script was told
(`/hooks/deliveries`). Extra: `.ics` import, date-phrase parsing (`/time/parse`).

## The access boundary (later milestones depend on it)
* Every file operation in the project goes through `Boundary.resolve()` / `list_dir()`. M6 (indexing)
  and M8 (per-assistant limits) will build on it, never around it.
* Paths are always (workspace name, relative path). The text is checked first (absolute, `..`, `:`,
  NUL, device names -> 422). This check never looks at the disk, so it cannot leak anything.
* Then the real path (links followed) must be inside the workspace, compared folder by folder
  (`workspace-old` is not inside `workspace`).
* Hidden names (starting with `.`) are treated as outside: not listed, not readable, not writable.
  The seed's `.hidden-settings` holds key-like values; hidden files are where tools keep such things.
* Outside, hidden and missing give the same 404 "not found in workspace". "Was I ever allowed to know
  it exists?" -> no, so the answer must not differ.

## Time rules
* Stored: UTC. Shown: `start_local` in the event's own zone.
* A repeating event repeats on its own wall clock: "Monday 10:00 New York" stays 10:00 in New York
  across the clock change, so its UTC time moves by an hour.
* An occurrence is named by its original local start (`2026-03-16T10:00`). Moving or cancelling one
  stores an exception under that name; restoring removes it.
* A local time skipped by the clock change moves forward by the gap; a time that happens twice means
  the first one (RFC 5545; Python `fold=0`).
* Changing a series' start, time zone or rule clears its exceptions: they named the old occurrences.
* A clash is an overlap of real (UTC) times. It is a hint, not a refusal.

## Changes to records from out-of-date copies
| Situation | Answer |
|---|---|
| PATCH without If-Match | 428 precondition_required |
| PATCH with an old version, different fields | 200, merged (M2 rule) |
| PATCH with an old version, same field | 409 conflict, lists the fields and the current version |
| DELETE / restore with an old version | 412 precondition_failed (nothing to merge) |
| File PUT on an existing file without ETag / with an old ETag | 428 / 412 |
| `If-Match: *` | Overwrite on purpose |

## Safe retries
Same `Idempotency-Key` + same request -> the stored answer (`Idempotent-Replayed: true`), the work
is not done again and hooks are not told twice. Same key + different request -> 422. A key still
being worked on -> 409 + Retry-After. Failed requests are not stored, so a retry can try again.
Known limit: if the process dies after the work but before the answer is stored, a retry repeats
the work. The window is milliseconds; M4's job queue can close it.

## Versions and phase-out
v1 = plain arrays for lists; v2 = pages (`items`, `count`, `limit`, `offset`, `next_offset`). Both call
the same services. v1 answers carry `Deprecation`, `Sunset: 30 Jun 2027` and a `Link` to v2, and every
call is recorded with its `api_version`, so the user can see which scripts still use v1. After the
sunset date v1 answers 410 and names v2. Only v2 is in `/openapi.json`.

## Hooks
Configured only in config.toml (never through the API, so nobody on the API can make the assistant
run programs). Events: `task.created/updated/completed/reopened/deleted/undeleted`,
`event.created/updated/deleted/undeleted/occurrence_changed`; patterns like `task.*` and `*`.
One try in M3; M4 moves deliveries onto the job queue with retries.

## Deviations / limits
* File delete and move are not offered in M3: they come with M8's dry-run and approval (G32).
* Rate limiting is per client address; locally that is one bucket for everything (G36).
* `/docs` is a small page of our own rather than Swagger UI (G31).
