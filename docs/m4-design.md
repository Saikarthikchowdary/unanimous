# M4 Design note: Concurrent work, streaming and background jobs

## What was built and why

| Brief item | What was built | Where |
|---|---|---|
| Endpoints stay responsive during slow work | Slow work runs as **jobs** in their own threads, never inside a request. Short database transactions (SQLite WAL), so a job never holds the database for long | `jobs/worker.py` |
| Output sent bit by bit; the client can stop it | **Answer streams** over Server-Sent Events and a WebSocket. Closing the connection or sending `stop` really stops the producer (recorded) | `api/streams.py` |
| A job queue that survives restarts, with priorities, growing retry waits, and a rule for jobs that keep failing | The `jobs` table in SQLite: priority, `run_at`, attempts, lease. Failures wait 30 s, 60 s, 120 s… (max 1 h). After the last attempt a job is **dead**: kept, shown, retried only by hand | `storage/jobs.py` |
| A work limiter | At most `job_workers` jobs at once (live setting), plus a limit per kind. Kinds can be paused | `jobs/worker.py` |
| A missed-work rule per kind | `run_late`, `merge` or `drop` for each kind, shown by `GET /jobs/kinds` | `jobs/handlers.py` |
| Scheduled one-off and repeating jobs: reminders, a daily briefing | The `schedules` table, using the M3 time rules (RRULE on the wall clock, DST gaps and overlaps); fixed or floating time zone | `jobs/scheduler.py`, `services/schedules.py` |
| Resumable, safety-checked uploads; cancellable long imports | Uploads in pieces with `Content-Range`, a content check before a file enters a workspace, and a calendar import that stops between events and resumes from a checkpoint | `services/uploads.py`, `filecheck.py` |
| One live progress feed for many things | One numbered stream of messages (jobs, uploads, reminders, briefings, schedules, notifications): `GET /activity` for the picture now, then `GET /feed` or the WebSocket | `progress.py` |
| Caching without out-of-date answers | A result is reused only while the database's change counters for its tables are unchanged | `cache.py` |
| Job and queue observability | Every step is recorded through the M1 recorder (list below) | everywhere |

## Life of a job

```
            enqueue (priority, run_at, dedupe_key)
                 |
                 v
   +-------->  queued  --claim (one UPDATE; best priority, then oldest)-->  running
   |             |                                                           |
   |  user       | cancel                         ok -----------------------+--> succeeded
   |  retry      v                                temporary error ---------+--> queued, later
   |          cancelled <-------- user cancel (checked between steps) -----+      (30 s, 60 s, 120 s ... max 1 h, +-20 %)
   |                                              permanent error / last --+--> dead (+ notification, job.dead hook)
   +---------- dead / cancelled / dropped         app stopped: lease runs out --> queued again ("interrupted" = an attempt)
```

* **Claiming is one statement**: `UPDATE jobs SET status='running' ... WHERE id = (best queued job) AND status='queued'`.
  Two workers, even in two processes, can never take the same job.
* **Leases**: a running job holds a 60 s lease that is renewed while it runs. If the app dies, the lease runs out and the
  job goes back to the queue. The interruption counts as an attempt, so a job that crashes the app every time ends up
  dead instead of looping.
* **At least once**: after a crash a job may run twice, so every handler is safe to repeat. A reminder checks for the
  notification it already made. An import skips events it already has (stable ids) and continues from its checkpoint.
  An upload check looks at the upload's status first.
* **Dedupe**: the same work (`dedupe_key`) can wait only once, enforced by a unique index on queued and running jobs.
* **Dead** (gap G52): kept with every attempt's error (`GET /jobs/{id}` shows `attempt_log`); a notification, the
  `job.dead` hook and "failing" in `/activity`. The user retries it with `POST /jobs/{id}/retry` once the cause is fixed.

## The work limiter

* Jobs run in **their own threads** (`job_workers`, default 2, changeable while running, at most 16). Web requests run on
  the web server's threads and event loop, which jobs never use. A burst of 500 queued jobs still occupies only 2 threads.
* **Per-kind limits**: one import at a time, two hook scripts, two upload checks. A kind can be **paused** and resumed;
  the paused state is stored, so it survives restarts.
* **Order**: smaller priority number first (reminders 10, normal work 50, imports and clean-up 90), then the oldest.
* **Measured**: `test_requests_stay_fast_while_a_burst_of_background_work_runs` (200 CPU-heavy jobs; the median request
  takes < 300 ms; blocked, it would take about 5 s) and `test_the_live_server_answers_while_jobs_and_a_stream_run` (a real uvicorn server, a feed open,
  100 jobs).
* **Threads or processes?** (stretch item) `python scripts/process_vs_thread.py` runs 4 heavy pure-Python steps and
  measures a small request every 10 ms, counted from when it should have started. On this laptop:

  | heavy steps run in | median request delay | slowest | 4 heavy steps took |
  |---|---|---|---|
  | nothing running (baseline) | 1.1 ms | 11 ms | - |
  | 2 threads | 12.6 ms | 109 ms | 0.96 s |
  | 2 processes | 1.0 ms | 2 ms | 0.55 s |

  Threads share one GIL: a long pure-Python step makes every request wait its turn, and two steps do not really run at
  the same time. Processes have their own GIL. Today's jobs mostly **wait** (disk, scripts, the database), and waiting
  releases the GIL, so threads are right for them and need no copying. A heavy pure-Python step (M6 embeddings or
  parsing large documents, for example) should go to a process pool.

## What happens to work missed while the app was off

| Kind | Priority | Missed one-off run | Missed repeating runs | Why |
|---|---|---|---|---|
| `reminder.fire` | high | runs late, says how late | **merged**: shown once, "missed 3 times" | a late reminder still matters; five copies would be noise |
| `briefing.daily` | normal | - | **merged**: ONE briefing covering the whole time away | three old briefings are noise |
| `maintenance.daily` | low | - | **dropped**, written down with the reason | only the newest clean-up matters |
| `hook.deliver`, `upload.check`, `import.calendar` | - | not scheduled: waiting work simply runs | | |

* "On time" means less than 2 minutes late. At most 50 late runs of one schedule are still done (`run_late`).
* Work already in the queue is never lost: it runs when the app starts again.
* Firing is **one transaction**: the schedule moves on and its jobs are added together, guarded by "next_run_at is
  still what I read". Two schedulers, or a restart, can never fire the same occurrence twice (each occurrence also has a
  unique dedupe key).
* `GET /jobs/kinds` shows this table, and the note of a dropped run says why it was dropped (stretch: see why a job
  was dropped or delayed; a waiting job's note says "attempt 2 of 5 failed; next try in 60 s").

## Time rules for schedules (M3 rules plus travel)

* A schedule stores a **wall-clock start** ("2026-03-09T07:30") and a repeat rule, so 07:30 stays 07:30 when the clocks
  change. A time skipped by a clock change moves forward; a time that happens twice fires once (the first).
* **Fixed** (the default for reminders): the time zone is stored. **Floating** (the default for the briefing and the
  clean-up): no zone is stored; it follows the `timezone` setting. When she travels and changes that setting, the
  briefing comes at 07:30 where she is (gap G49).
* Occurrences are named by their wall-clock time, and a schedule remembers the last name it fired. Flying west, the
  Friday 07:30 briefing she already had in India is not repeated at 07:30 in London (gap G50).
* Reminders in words use the M3 phrase rules ("Monday at 7am"). A day without a time means 09:00. A one-off time in
  the past is refused.

## Uploads

```
POST /api/v2/uploads {"filename", "size", "workspace", "folder", "sha256"?, "action"?}
     -> type, size, name and folder are checked now: nothing is sent for a file that will be refused
PUT  /api/v2/uploads/{id}   Content-Range: bytes 0-1048575/5000000   (pieces of at most max_request_kb)
     -> {"received", "next_offset"}; a gap answers 409 with "resume_from"
GET  /api/v2/uploads/{id}   -> where to continue after a dropped connection or a restart
last piece -> "checking" (job upload.check) -> "stored" in the workspace, or "rejected" with the reason
```

* Bytes are written at their exact offset and flushed to disk before the server says "received". A repeated piece
  changes nothing, and an overlapping piece is trimmed. Progress is kept in the database, so uploads resume after a
  restart.
* The data waits in `data/uploads/<id>.part`, **outside every workspace**, until the check passes.
* The content check (`filecheck.py`) reads bytes, never runs or opens anything:

  | Problem | Result |
  |---|---|
  | empty, or only blank lines | refused: "the file is empty" |
  | type not on the list | refused before the upload starts: "unsupported type .xyz" |
  | a program or script (Windows, Linux, Mac, `#!`), whatever its name | refused |
  | content of another type than the name says | refused: "named .pdf but the content is a ZIP archive" |
  | PDF without `%PDF-` at the start or `%%EOF` near the end | refused: "damaged or not a PDF" / "damaged or incomplete PDF" |
  | Office file that is not a real Office package, has macros, or would expand > 100x (zip bomb) | refused |
  | text that is not UTF-8, contains binary data, invalid JSON, an .ics without a calendar | refused |
  | an image | accepted, with a note: its text cannot be searched (no OCR) |
  | a CSV with rows of different lengths | accepted, with a note |
  | the sha256 the sender gave does not match | refused: "arrived damaged" |
* A stored file **never replaces** an existing one: it becomes "name (2).ext". The move is atomic, so the file appears
  complete or not at all.
* Cancel deletes the data. Unfinished uploads expire after `upload_expiry_hours` (nightly clean-up).
* `action: "import_calendar"` starts an import job for the stored .ics file.

## Long imports

`POST /api/v2/imports/calendar {"workspace", "path"}` adds an `import.calendar` job (one at a time, low priority):

* It imports one event at a time, reports progress on the feed, and checks "was I cancelled?" between events.
* **Cancel** (`POST /jobs/{id}/cancel`): it stops between two events and reports "stopped after 23 of 40 events". The
  imported events stay, each one complete.
* **Retry** the same job: it continues from its checkpoint. Importing the file again never duplicates anything (each
  UID gives a stable id).
* Interrupted by a restart: the job comes back through its lease and also continues from its checkpoint.

## Streams and the live feed

**Answer streams** (the briefing word by word; M5 adds the LLM as another source of the same stream):

* SSE `GET /api/v2/briefing/stream?pace_ms=40` sends `event: chunk` messages and then `event: done`. Closing the
  connection stops the producer.
* WebSocket `/api/v2/ws`:
  `{"type": "stream", "id": "s1", "source": "briefing"}` → `chunk` … ; `{"type": "stop", "id": "s1"}` →
  `{"type": "stopped", "chunks": 6}`.
* Each stream records `stream.started`, then `stream.finished` with `reason` (`completed` or `stopped`) and how many
  pieces were sent. The producer's own `stream.producer_closed` records how far it got: proof it stopped working, not
  just that nobody listened.

**The feed** (`progress.py`): one stream of numbered messages about everything.

```
{"seq": 42, "ts": "...", "topic": "job", "id": "17", "type": "progress", "data": {"done": 3, "total": 10}}
topics: job, upload, reminder, briefing, schedule, notification, queue
```

* Start with `GET /api/v2/activity`: what is running, waiting and failing; the next schedules; active uploads; unread
  notifications; and `seq`, the feed position the picture was taken at.
* Then `GET /api/v2/feed?after=<seq>` (SSE; the browser reconnects with `Last-Event-ID`), or the WebSocket's
  `subscribe` with `after`.
* The last 1000 messages are kept in memory. A reader that missed more than that, or whose numbers come from before a
  restart, gets one `resync` message: read `/activity` again.
* A slow reader never slows the publisher or grows memory: each reader has a bounded queue. When it overflows, the
  queue is emptied and the reader gets `resync`.
* The feed is for live progress only. What happened is kept in the database (jobs, notifications, uploads), so a
  restart loses nothing but the numbering.

**Security** (gap G59): SSE uses the normal bearer token. The WebSocket takes the token in the header or as the first
message within 5 s. Host must be local, an `Origin` (if sent) must be a local page, and messages over 64 KB are refused.
WebSockets do not follow the browser's CORS rules, so without these checks a website open in the browser could use the
socket.

## Caching without stale answers

* A result is stored with a **fingerprint**: the change counters of the tables it was made from. The database adds one
  to a table's counter on every insert, update and delete (triggers, migration 0004), whoever makes the change: the API,
  a job, or the CLI in another process.
* Reused only while the counters are unchanged; there is no "keep for 5 minutes" (gap G57). Timestamps were not enough
  on Windows (G46).
* Used for expanding repeating events (calendar reads, clash hints, the briefing) and for the briefing itself.
  `cache.hit` records the time saved; `cache.miss` records the reason (`new`, `changed`).

## Observability (same M1 recorder, `data/runs/<date>/<run>/events.jsonl`)

| Event | Details |
|---|---|
| `job.enqueued`, `job.merged` | kind, priority, run_at, dedupe key |
| `job.started` | `wait_ms` (late against its due time), `queued_ms`, attempt, worker |
| `job.retry_scheduled` | error (secrets masked), `retry_in_s`, next attempt |
| `job.succeeded`, `job.cancelled`, `job.dead`, `job.recovered`, `job.lease_lost` | duration, attempt |
| `queue.paused`, `queue.resumed`, `jobs.started` | |
| `schedule.created`, `schedule.missed` (rule, missed, queued, dropped), `schedule.rezoned`, `schedule.disabled` | |
| `reminder.fired` (late_seconds, merged), `import.resumed` | |
| `upload.started`, `upload.piece`, `upload.duplicate_piece`, `upload.received`, `upload.check`, `upload.rejected`, `upload.refused`, `upload.cancelled`, `upload.expired` | sizes, types; never content |
| `stream.started`, `stream.finished`, `stream.producer_closed`, `ws.connected`, `ws.closed`, `ws.refused` | |
| `cache.hit`, `cache.miss` | saved / spent time |

## What survives a restart

| Kept in SQLite | In memory only |
|---|---|
| jobs (queued, running → recovered, history, attempts), paused kinds, schedules and their last run, notifications, uploads and how much arrived (+ the `.part` file) | the feed's last 1000 messages and its numbering (readers get `resync`), cached results |

## Deviations / limits

* No user interface: reminders and briefings become notifications, feed messages and hooks (G48).
* Scanned images are accepted but not read (no OCR); M6 decides whether text extraction is needed.
* Only the briefing is streamed in M4; the LLM joins in M5 (G62).
* New features are under `/api/v2` only (G60).
* Several `assistant serve` processes on one database would share the queue safely (atomic claims, leases, guarded
  firing), but the feed is per process. One process is the supported setup.
