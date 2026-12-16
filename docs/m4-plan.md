# M4 plan: Concurrent work, streaming and background jobs

**Builds on:** M1 (live settings, observability), M2 (SQLite storage the queue lives in, merge rule when a
job and the user touch the same record), M3 (safe retries, repeat and time-zone rules, hooks, boundary).

## What I will build
| Brief item | How |
|---|---|
| Endpoints stay responsive during slow work | Slow work runs as jobs in their own worker threads, never in the request; small transactions (SQLite WAL) so jobs never hold the database for long |
| Output sent bit by bit, client can stop it | Server-Sent Events (`GET /feed`, `GET /briefing/stream`) and a WebSocket (`/api/v2/ws`) with a `stop` message; the producer is really stopped (M5 will plug the LLM in here) |
| Job queue that survives restarts | `jobs` table: priority, `run_at`, attempts, lease; a crash leaves a lease that expires, and the job is picked up again |
| Retries with growing waits; jobs that keep failing | wait = base × 2^(attempt-1), capped, ±20 % spread; after the last attempt the job is **dead**: kept with every attempt's error, shown to the user, retried only by hand |
| Work limiter | at most `job_workers` jobs at once (live setting) plus a per-kind limit; user requests use their own threads |
| Rule per job kind for work missed while off | a table in code, shown by `GET /jobs/kinds`: reminders run late (marked late), repeating reminders and the daily briefing are **merged**, maintenance is **dropped** |
| Scheduled one-off and repeating jobs, reminders, daily briefing | `schedules` table using the M3 rules (RRULE on the wall clock, DST gap/overlap); fixed time zone or "floating" (follows the `timezone` setting when the user travels) |
| Resumable, safety-checked uploads; cancellable long imports | `POST /uploads`, then `PUT` chunks with `Content-Range`; the server says where to resume; content is checked (empty, damaged, disguised, executable, unsupported) before it enters a workspace; imports check "cancel?" between records |
| One live progress feed for many things | an in-process hub with a numbered ring buffer: jobs, uploads, reminders, briefings on one connection; `Last-Event-ID` to catch up; `GET /activity` for the starting picture |
| Caching without stale answers | results are kept only together with a fingerprint of the data they came from; any change to that data means recompute |
| Job and queue observability | `job.enqueued/started(wait_ms)/retry_scheduled/succeeded/dead/cancelled/recovered`, `schedule.missed`, `upload.*`, `stream.*`, `cache.*` through the M1 recorder |

Hook deliveries (M3) move onto the queue, so a failing script is now retried (promised in G38).

## Seed items used (Seed Data Guide, M4 row)
| Seed item | Situation | Expected behaviour (decided before testing) |
|---|---|---|
| `documents/misc/broken-report.pdf` | file that is not what it claims | rejected: "damaged or not a PDF" |
| `documents/misc/empty.txt` | empty file | rejected: "the file is empty" |
| `documents/misc/unsupported-data.xyz` | unsupported type | rejected: "unsupported type .xyz" |
| `documents/misc/scanned-receipt.png` | scanned image | accepted, with a note that its text cannot be searched (no OCR) |
| every other file in `documents/` | normal documents, sent in chunks with one interruption | accepted, byte-for-byte identical in the workspace |
| `inbox/` items | things arriving while a long import runs | their uploads finish while the import is still running |
| `calendar/partner-calendar-export.ics` | long import, cancelled halfway | stops, reports what was done; running it again finishes it without duplicates |
| `phrases/time-phrases.json` + March 2026 | reminders and "what was missed over the weekend" | laptop off Fri evening to Mon: one merged briefing covering the weekend, each reminder fired exactly once (late ones marked late) |

## Risks
* A job and a user request writing at the same moment -> M2 merge rule + short transactions + `busy_timeout`.
* Two workers taking the same job -> one atomic `UPDATE ... WHERE status='queued'` claims it.
* A job that crashes the whole process again and again -> "interrupted" counts as an attempt, so it ends up dead.
* Scheduled work firing twice after a restart -> each occurrence gets a unique key; the next run time is moved in the same transaction that queues the job.
* A slow reader of the feed growing memory without limit -> bounded queue per reader; overflow sends "resync".
* WebSockets are not covered by browser CORS rules -> token required in the first message, and an Origin check.
* Uploaded files that execute or explode (zip bombs) -> content check before they enter a workspace.

## Assumptions / could not tell from the brief
See gap log G47–G64: what a reminder "does" with no UI, whose 7 a.m. after travel, how a missed briefing is merged,
what "dead" means, chunk size, which file types, what cancel keeps, caching rule, feed authentication.

## Done when
* Every row above has a passing test, and the seed tests pass on the seed laptop.
* `assistant serve` runs the API, the scheduler and the workers together; `scripts/demo_m4.py` runs Lena's week.
* All M1–M3 tests still pass.
