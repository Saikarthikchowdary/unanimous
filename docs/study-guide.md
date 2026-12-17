# Local Desktop Assistant: study guide (M1 to M7)

One document to read before the evaluation. It covers:
- what the project is and the rules it follows
- how the pieces fit together
- what each file does
- what each milestone built, how, and why
- how to show it working
- the questions an evaluator is likely to ask

**Where the rest is:**
- Exact details for each milestone: `docs/mN-plan.md` (the plan written before coding) and `docs/mN-design.md` (where each deliverable is in the code).
- Every decision on a gap in the brief: `docs/gap-log.md` (G1 to G127).

---

## 1. What the project is

The project is the **backend of a personal assistant that runs entirely on your own laptop**. It has no screen. You use it through:
- a **command line**: `python -m assistant ...`
- a **local web API**: `http://127.0.0.1:8765/api/v2`, with try-it-yourself docs at `/docs`

Milestones M1 to M7 are built, tested, committed and pushed to `github.com/Saikarthikchowdary/unanimous`. M8 to M10 come next.

| Milestone | In one line |
|---|---|
| M1 Foundation | Settings from several places, logs without secrets, a record of every run |
| M2 Data layer | Tasks, events, notes, conversations and memories in one SQLite file, with history, search, trash and safe upgrades |
| M3 Service layer and API | The same rules behind a local API with one token, safe retries, edit conflicts, repeating events and folder limits |
| M4 Background work | Slow work runs as jobs that survive restarts. Reminders, a daily briefing, resumable uploads, a live progress feed |
| M5 LLM gateway and assistants | One gateway for every model call (retries, fallback, cost). Chat assistants that use tools |
| M6 Knowledge and RAG | Indexes your documents and answers with citations ([S1]). Keyword plus meaning search, warns about contradictions |
| M7 LangGraph and memory | Multi-step assistants (meetings, presentations, emails) that survive a restart, plus a long-term memory you control |

### 1.1 The ground rules (the evaluator will check these)

| Rule from the brief | How this project meets it |
|---|---|
| Local first | All data is in the `data/` folder on your laptop |
| Only LLM calls leave the machine | The only internet call is to the Claude API. No analytics, no cloud database. The M6 document models are downloaded once with a command you run; after that, Hugging Face offline mode is forced on. A test proves that a whole conversation makes no network connection (`tests/test_llm_network.py`) |
| SQLite only | `data/assistant.db`, plus `data/runs.db` for M7 run checkpoints. Both are SQLite files. No Redis, Celery, Postgres, Kubernetes or ChromaDB |
| Single local API token | `ASSISTANT_API_TOKEN` in `.env`. No user accounts, no roles |
| Bring your own key | `ANTHROPIC_API_KEY` in `.env`. When it is missing you get a clear `no_key` error, not a crash |
| Never commit secrets | `.env`, `config.toml`, `data/` and the seed data are in `.gitignore` from the first commit |
| Earlier work keeps working | The whole test suite runs after every milestone: 507 passed and 47 skipped at M7. The skipped ones are seed tests that need the seed folder |
| Tests for every deliverable | The tests use **fake, scripted models**, so they cost nothing and need no internet |

### 1.2 How every milestone was done

1. **Plan before code.** `docs/mN-plan.md` is the "Before you code" plan the brief asks for.
2. **Find the gaps.** The brief is vague on purpose. Each unclear point gets a decision and a reason in `docs/gap-log.md`.
3. **Build and test.** Code goes in `src/assistant/`, tests in `tests/`, and seed-data tests in `tests/seed/`.
4. **Show it.** `docs/mN-design.md` maps each deliverable to the code. Demo scripts are in `scripts/demo_mN.py` (M2 to M6). The manual checks are in `docs/mN-output-testing.md` (M5 to M7).
5. **Commit.** You push.

---

## 2. How the pieces fit

The code is built in **layers**. Each layer only calls the layer below it. So the command line, the API and the AI assistants all go through the same rules: an assistant cannot do anything the API could not.

```
                    Foundation (M1): settings, logging, run records, secret masking (used by every layer)

        Command line (cli.py)                         Local API (api/, FastAPI, 127.0.0.1 only, one token)
                  \___________________________________________/
                                       |
     +-------------------+-------------------+-----------------------+-------------------------+
     | Services (M2-M3)  | Documents (M6)    | Assistants (M5, M7)   | Multi-step runs (M7)    |
     | services/         | knowledge/        | assistants/           | workflows/              |
     | tasks, calendar,  | index, search,    | one chat turn,        | LangGraph graphs:       |
     | notes, files,     | contradictions    | tools, memory         | meeting, presentation,  |
     | memories          |                   |                       | email                   |
     +-------------------+-------------------+-----------------------+-------------------------+
                |                                             |
     Background jobs (M4, jobs/)                    LLM gateway (M5, llm/)
     queue, workers, schedules, live feed           retries, fallback, cost records
                |                                             |
     SQLite storage (M2, storage/)                  Claude API  <-- the ONLY thing that goes online
     data/assistant.db, data/runs.db
```

### 2.1 The path of one request

Example: `POST /api/v2/tasks {"title": "Send charter"}`.

1. **Security** (`api/security.py`):
   - Is the bearer token right? The comparison takes the same time whatever the token, so the time taken gives nothing away.
   - Was the request sent to 127.0.0.1?
   - Is it under the rate and size limits?
2. **Validation:** the route (`api/routes/records.py`) checks the body against a pydantic schema (`api/schemas.py`). A bad body gets a 422.
3. **Service** (`services/tasks.py`) applies the business rules.
4. **Storage** (`storage/repository.py`) writes the row in one transaction and saves a history snapshot.
5. **After the write:**
   - your hook scripts run (`hooks.py`)
   - the live feed announces the change (`progress.py`)
   - the request is recorded with its `request_id` (`observability.py`)

### 2.2 The path of a chat message (M5 to M7)

1. `assistants/service.py` builds the prompt: the assistant's instructions, your trusted memories, rules such as "never on Fridays", and a shortened history.
2. `llm/gateway.py` calls Claude. It retries, falls back to another model and records every try with its cost.
3. When Claude asks for a tool (for example "create a task"), `assistants/tools.py` calls the **same services** as the API.
4. The reply is saved. Then a background job may learn new facts about you from the conversation (M7).

### 2.3 The path of an M7 run

`POST /runs` creates a run and queues an M4 job (`workflow.run`). A worker runs the LangGraph graph. After every step, a checkpoint is saved to `data/runs.db`. If the laptop dies, the job's lease runs out, the next start takes the job back, and the graph continues from the last checkpoint.

---

## 3. File map: what each file does

All code is in `src/assistant/`.

### 3.1 Top-level files (mostly M1 and M3)

| File | What it does |
|---|---|
| `settings.py` | Reads settings in a fixed order, from weakest to strongest: defaults, `config.toml`, `.env`, environment variables, then `--set`. Refuses unknown names ("did you mean…"). Some settings apply live, without a restart (`LIVE_SETTINGS`) |
| `logging_setup.py` | Logs: readable text on screen, JSON lines in `data/logs/assistant.log` |
| `redact.py` | Masks secrets (key-shaped text, sensitive field names, known secret values) before anything is written |
| `observability.py` | One folder per run, `data/runs/<date>/<run_id>/`, holding `run.json` and `events.jsonl`. Each event has a time, status, duration and cost |
| `domain.py` | Shared terms: Task, Event, Note, statuses, priorities. All times are in UTC |
| `bootstrap.py` | Starts things in the right order: settings, logs, database, services |
| `cli.py`, `__main__.py` | The `python -m assistant ...` commands |
| `seed.py` | Checks and imports the seed (sample) data |
| `boundary.py` | **Workspaces:** the only folders the assistant may touch. Blocks `..`, links that lead outside, and hidden files |
| `recurrence.py`, `timephrases.py`, `ics.py` | Repeating events (RRULE), including clock changes. Phrases like "Monday at 7am". Importing `.ics` calendars |
| `hooks.py` | Runs your own scripts when tasks or events change (JSON on stdin, no shell) |
| `clock.py`, `progress.py`, `cache.py`, `filecheck.py` | M4: a testable clock; the live feed hub; a cache that is never out of date; a check of an uploaded file's real content |

### 3.2 `storage/` (M2): everything that touches the database

| File | What it does |
|---|---|
| `db.py` | Opens SQLite safely: WAL mode, foreign keys on, full sync, busy timeout |
| `models.py` | The tables (SQLAlchemy). M7 added `wf_runs`, `meetings`, `commitments` and `memory_blocks`, plus new memory columns |
| `repository.py` | One repository per kind of record, with plain dicts in and out. Handles history, restore, trash, and the conflict rule for two writers |
| `search.py` | Full-text search (FTS5) over notes, tasks and messages |
| `retention.py` | What is moved to the trash and later deleted, with a preview |
| `migrate.py`, `migrations/` | Alembic schema upgrades 0001 to 0007. A backup is made first, and every upgrade can be undone (downgrade) |
| `idempotency.py`, `hooklog.py` | M3: remembers `Idempotency-Key`s so a retried request is not done twice; logs what each hook was told |
| `jobs.py`, `schedules.py`, `uploads.py` | M4: the job queue (priority, lease, retries); reminders and notifications; upload state |
| `llm.py` | M5: the model catalog, every request and try with its cost, feedback, prompt versions |
| `knowledge.py` | M6: sources, documents, passages, vectors, the keyword index, conflicts, quality scores |
| `workflows.py` | M7: `RunStore` (runs), `MeetingStore` (meetings, commitments, forget-for-good blocks) |

### 3.3 `services/` (M3 onwards): the business rules, with no HTTP

| File | What it does |
|---|---|
| `tasks.py`, `calendar.py`, `notes.py`, `files.py`, `records.py` | Tasks, events (repeats, clashes), notes, files inside workspaces, and shared record logic |
| `container.py` | Builds one `Services` object that the API, the CLI and the assistants all share |
| `schedules.py`, `briefing.py`, `uploads.py` | M4: reminders, the daily briefing, uploads in pieces |
| `memories.py` | M5 memory, rewritten in M7: learn, tidy, confirm, correct, forget for good, "why", pause |
| `errors.py` | Errors in the services' own words (not found, conflict, not allowed) |

### 3.4 `api/` (M3): the local web API (FastAPI)

| File | What it does |
|---|---|
| `__init__.py` | `create_app()`: registers the routes and records every request |
| `security.py` | The token, the host check, rate and size limits |
| `http.py`, `errors.py`, `schemas.py` | ETag and If-Match handling; one error format (`{"error": {code, message, details, request_id}}`); request and response shapes |
| `versions.py` | `/api/v2` is current. `/api/v1` still works and says when it will stop |
| `docs_page.py` | A `/docs` page that loads nothing from the internet |
| `streams.py` | M4: Server-Sent Events and the WebSocket |
| `routes/records.py` | Tasks, events, notes, files, projects |
| `routes/background.py` | M4: jobs, reminders, briefing, uploads, `/activity`, `/feed` |
| `routes/llm.py` | M5: models, chat, conversations, usage and cost, memories |
| `routes/knowledge.py` | M6: sources, indexing, search, conflicts, quality score |
| `routes/workflows.py` | M7: `/runs`, `/meetings`, `/commitments`, memory control |

### 3.5 `jobs/` (M4): background work

| File | What it does |
|---|---|
| `kinds.py` | Each job kind's priority, limit, and what happens to work missed while the laptop was off |
| `handlers.py` | The code for each kind: imports, reminders, `knowledge.index`, `workflow.run`, `memory.learn`, `memory.tidy`, maintenance |
| `worker.py` | Runs jobs in threads, limited by `job_workers` |
| `scheduler.py` | Turns schedules (reminders, briefings, nightly tidy) into jobs on time |
| `context.py`, `system.py` | What a running job can do (progress, check for cancel, checkpoint); system jobs |

### 3.6 `llm/` (M5): every model call goes through here

| File | What it does |
|---|---|
| `gateway.py` | **The one place that calls models.** It waits for a free slot, retries, falls back to the next model, checks the answer and records every try |
| `catalog.py`, `pricing.py` | Models and prices stored in the database; cost computed exactly with `Decimal` |
| `providers.py`, `keys.py` | Anthropic (and any LangChain provider); keys read only from the environment |
| `errors.py` | Failure kinds: timeout, rate_limit, credit, no_key, refusal… |
| `chat_model.py` | Lets LangChain and LangGraph use our gateway as if it were a normal chat model |
| `usage.py` | Cost reports by model, day, assistant or prompt version |
| `fake.py` | **Scripted fake models for tests** (no internet, no cost) |

### 3.7 `assistants/` (M5, M6): the chat assistants

| File | What it does |
|---|---|
| `service.py` | One chat turn: build the context, call the gateway, run the tools, save, queue memory learning |
| `tools.py` | Tools that call the services: tasks, calendar, notes, memory (`remember`, `forget`, `why_do_you_believe`) |
| `knowledge_tools.py` | M6: search documents, read a document, contradictions, tables |
| `context.py` | Shortens long histories (summarises the oldest part) |
| `rules.py` | Standing rules such as "never schedule on Fridays", enforced by the calendar itself |
| `prompts.py`, `prompts/*.md` | Versioned prompts. A file in `data/prompts/` replaces a built-in one |

### 3.8 `knowledge/` (M6): documents and RAG

| File | What it does |
|---|---|
| `parsers.py` | Reads 9 formats (PDF, Word, Excel, slides, Markdown, CSV…). Says why a file cannot be used |
| `chunking.py` | Cuts documents into passages of up to 1200 characters, carrying 150 characters over to the next passage |
| `indexer.py` | Reads only what changed; spots moved files and copies; saves a checkpoint after every file |
| `models.py`, `download.py` | The two local models (meaning search, re-ranker), downloaded once and then used offline |
| `retrieval.py` | Keyword search plus meaning search, merged, then re-ranked. Each passage says why it ranked where it did |
| `conflicts.py` | Finds documents that disagree (different numbers or dates in similar sentences) |
| `tables.py`, `evaluate.py`, `service.py` | Read-only SQL over spreadsheets; the tracked quality score; ties it all together |

### 3.9 `workflows/` (M7): LangGraph multi-step assistants

| File | What it does |
|---|---|
| `runtime.py` | `RunService`: start, run (as an M4 job), resume, cancel, replay, branch, compare, steps, state, artifact |
| `common.py` | Shared helpers: ask the model for JSON (with one repair), sort failures into temporary and permanent, the partial-failure rule, quote checks |
| `meetings.py` | The meeting graph, saving meetings, commitments and tasks, trends across meetings |
| `presentations.py` | The presentation graph, brands, SVG charts, the title picture, HTML output |
| `email.py` | The email graph, masking sensitive values, warnings, checking the draft |
| `templates/*.html.j2` | Jinja2 templates: `base`, then `deck`, then `theme_standard`, each extending the one before |
| `brands/default.toml` | The default brand: colours, rules, tone, footer, logo |

### 3.10 Other folders

| Folder or file | What it is |
|---|---|
| `tests/` | 40 test files (`test_*.py`). `m4_helpers.py`, `m6_helpers.py` and `m7_helpers.py` hold the fake models and sample data. `tests/seed/` holds the tests on real seed data |
| `scripts/` | `demo_m2.py` to `demo_m6.py` (the brief's scenarios), the laptop2 bundles and download lists |
| `docs/` | Plans, designs, output-testing guides, the gap log, and this guide |
| `config.example.toml` | Every setting, explained. Copy it to `config.toml` |
| `requirements.txt`, `pyproject.toml` | Pinned versions; the package installs with `pip install -e .` |
| `.gitignore` | Keeps `.env`, `config.toml`, `data/` and the seed data out of git |

### 3.11 What is in `data/` (never committed)

| Path | What it holds |
|---|---|
| `assistant.db` | All records: tasks, events, notes, conversations, memories, jobs, model usage, documents, runs, meetings |
| `runs.db` | M7 LangGraph checkpoints (one per step of every run) |
| `backups/` | A copy taken before every schema upgrade |
| `logs/assistant.log` | JSON log lines, each with its run_id |
| `runs/<date>/<run_id>/` | The M1 run records (`run.json`, `events.jsonl`) |
| `models/` | The M6 local models |
| `artifacts/<run>/presentation.html` | M7 presentations |
| `brands/` | Your own brand files (optional) |

Many tables in `assistant.db` are empty, and that is normal. There is one database for all the milestones, and a table fills only when its feature is used. Tables named `*_fts_*` are SQLite's own internal search tables.

---

## 4. Milestones: what we built, how, and why

### M1: Foundation and Python core

**Goal:** a clean, repeatable project with settings, shared terms and observability.

**What we built:**
- A `src/` layout installed with `pip install -e .`, with pinned versions in `requirements.txt`.
- **Settings from 5 places**, weakest to strongest: defaults, `config.toml`, `.env`, environment variables, then `--set NAME=VALUE`. The last one wins.
  - A wrong name gets "did you mean…".
  - A bad value names the setting, the value and where it came from.
  - Secrets show as `***`.
- **Live settings:** some settings change without a restart. The file's modification time is checked on every read. An invalid edit is ignored and the old settings stay (G10).
- **Secrets only in `.env`** or the environment. A secret placed in `config.toml` or on the command line is refused (G9).
- **Logging:** text for people and JSON for tools. Masking works in three layers: sensitive field names, key-shaped text, and known secret values.
- **Observability:** every start of the app is a "run" with its own folder of events (time, status, duration, cost). `assistant runs` lists them.
- **Domain models** with a `schema_version`, so a note saved on the first day still opens later.

**Why, and what we rejected:**
- `pydantic-settings` was dropped: its order of precedence is hidden, and our own 10-line merge is easy to explain (G11).
- No file-watcher thread: checking the file's modification time is enough.
- No OpenTelemetry or Langfuse: they send data off the machine.
- Times are stored in UTC: local times are ambiguous at clock changes.

**Show it:** `python -m assistant check`, `python -m assistant runs`, `tests/test_settings.py`.

### M2: Data layer

**Goal:** lasting storage with safe upgrades, history, search and retention.

**What we built:**
- One SQLite file, `data/assistant.db`.
  - Settings: WAL, `synchronous=FULL`, foreign keys on.
  - Every operation is one transaction.
- **Migrations with Alembic.**
  - The database upgrades itself at start-up, after making a backup.
  - Every migration can be undone (`db downgrade`).
- **Repositories** hide the database. The rest of the code only sees plain dicts.
- **History:** every change keeps a full snapshot. A restore is saved as a new version, so it can be undone too.
- **Two writers at once (field-level merge):**
  - If they changed different fields, both changes are kept.
  - If they changed the same field, it is a conflict that names the field.
  - Nothing is ever overwritten silently.
- **Search:** FTS5 full-text search over notes, tasks and messages. It is updated in the same transaction as the write.
- **Delete in two stages:** first the trash (restorable for 30 days), then purge.
- **Linking rules:** deleting a project takes its tasks with it. Notes and events stay.
- **Retention** with a preview of what is about to expire.

**Why:**
- "Last write wins" silently loses an edit.
- Locking a record lets a forgotten browser tab block everyone.
- Notes never expire by age, because they are your own writing (G19).

**Show it:** `python scripts/demo_m2.py` (Marcus's year), `python -m assistant db status`, `search`, `retention preview`.

### M3: Service layer and local API

**Goal:** the same rules behind a safe local API.

**What we built:**
- **Services** (`services/`): plain classes with no HTTP, shared by the API, the CLI and later the assistants.
- **FastAPI** on 127.0.0.1 only. It refuses to start on another address.
- **One token.** `serve` refuses to start without a token of 16 or more characters.
- **One error format** for everything. A 500 shows nothing internal.
- **Workspaces** (`boundary.py`):
  - The only folders the assistant may use.
  - `..`, absolute paths, device names and links that lead outside are refused.
  - Hidden files are invisible.
  - "Outside", "hidden" and "missing" all give the **same** 404, so nothing leaks.
- **Stale edits:**
  - Send the `ETag` back as `If-Match`.
  - A copy that changed other fields is merged.
  - A copy that changed the same field gets 409.
  - Leaving out `If-Match` gets 428.
- **Safe retries:** an `Idempotency-Key` is remembered for 24 hours, so a retry is not done twice.
- **Repeating events** with RRULE, keeping the same wall-clock time across clock changes. You can move or cancel a single occurrence. Clashes are flagged.
- **Rate limit** (429 + Retry-After) and **size limit** (413), both live settings.
- **API versions:** v1 still works, with Deprecation and Sunset headers.
- **Hooks:** your own scripts run on changes, with JSON on stdin and secrets removed.

**Why:**
- Our own `/docs` page: Swagger UI normally loads from a CDN, which breaks "only LLM calls leave the machine" (G31).
- The same 404 for everything outside a workspace, so an attacker cannot tell what exists.

**Show it:** `python scripts/demo_m3.py` (Aisha), `assistant serve`, then `http://127.0.0.1:8765/docs`.

### M4: Concurrent work, streaming and background jobs

**Goal:** slow work never blocks the API, and nothing is lost on a restart.

**What we built:**
- **A job queue in SQLite** (the `jobs` table). Each job has a priority, a time to run, a count of attempts and a lease.
  - **Claiming** is one SQL `UPDATE`, so two workers can never take the same job.
  - **Lease:** a running job holds a 60 s lease that it keeps renewing. If the app dies, the lease runs out and the job goes back into the queue.
  - **Retry waits grow:** 30 s, 60 s, 120 s… up to 1 h. After the last attempt the job is **dead**. It is kept and shown, and only retried by hand.
- **A work limiter:** `job_workers` at once, plus a limit per kind. Kinds can be paused.
- **Missed work:** each kind is set to `run_late`, `merge` or `drop` (for example a briefing missed while the laptop was off).
- **Schedules:** reminders ("Monday at 7am"), a repeating daily briefing, fixed or floating time zones.
- **Uploads in pieces** that continue after a dropped connection. The real content is checked before a file enters a workspace (a `.pdf` that is really an `.exe` is refused).
- **A calendar import** that can be cancelled and resumes from a checkpoint.
- **One live feed** (`/feed` Server-Sent Events, or a WebSocket). `/activity` shows everything at once.
- **Streaming answers** that really stop when the client disconnects.
- **A cache** that is reused only while the underlying tables have not changed.

**Why:**
- Celery and Redis are forbidden. A SQLite table plus leases gives the same safety.
- Threads for I/O-heavy work; `scripts/process_vs_thread.py` explains when a separate process is better.

**Show it:** `python scripts/demo_m4.py` (Lena), `GET /api/v2/activity`, `curl.exe -N .../feed`.

### M5: LLM gateway and first agents

**Goal:** call language models safely and cheaply, and offer assistants that use tools.

**What we built:**
- **One gateway** (`llm/gateway.py`). No code can call a model any other way.
  - It waits for a free slot (`llm_max_concurrent`).
  - It tries the first model, retrying with growing waits.
  - It then falls back through `llm_fallback_order`.
  - A provider with no key or no credit is skipped.
  - Every try is recorded (tokens, cost, prices at the time, reason).
  - When nothing is left: 503 `llm_unavailable`, listing every try.
- **Failure kinds** you can name in settings:
  - timeout, rate_limit and overloaded: retry, then fall back
  - credit, auth and no_key: skip that provider
  - bad_request: stop, because another model would refuse it too
- **Exact cost** with `Decimal`. Prices are stored with each try, so a later price change never rewrites history.
- **Model choice is checked:** an unknown or disabled model is refused. A stronger or dearer model needs `confirm: true`.
- **Assistants** (`general`, `personal`, `calendar`, `tasks`), built with LangChain `create_agent`. Their tools call the M3 services.
- **Conversations** are kept in our own database and can be read offline. Long histories are shortened by summarising.
- **Memory and rules:** "I prefer short answers" is remembered. "Never on Fridays" is enforced by the calendar code itself, not just the prompt.
- **Prompt versions**, compared on thumbs up/down and cost.
- **Keys are never stored, logged or returned.** Providers only report `key_present`.

**Why:**
- With one gateway, nobody can forget to retry, record or count cost.
- Only one key (Claude) was available, so fallback runs between Claude models. A second provider is built but switched off (G6).

**Show it:**
- `python -m assistant llm models`
- `python -m assistant chat calendar "move my standup to 3pm"`
- `python -m assistant llm usage --by day`
- `scripts/demo_m5.py` (Diego)
- `docs/m5-output-testing.md`

### M6: Knowledge and RAG

**Goal:** answer from your own documents, with sources, without leaving the laptop.

**What we built:**
- **Sources:** a folder inside a workspace, with folders to leave out. Indexing is the M4 job `knowledge.index`, so it gets progress, cancel, retry and resume.
- **9 file formats.** Every other file is listed with the reason it was not used (scanned, empty, too big…).
- **Only what changed is read again:**
  - size and time, then a content hash
  - unchanged, time only, moved, removed or a copy
  - one transaction per document and a checkpoint after each file
- **Hybrid search:**
  - **keyword** search (FTS5, BM25)
  - plus **meaning** search (embeddings, `all-MiniLM-L6-v2`)
  - merged by reciprocal rank fusion
  - then **re-ranked** by a cross-encoder (`ms-marco-MiniLM-L-6-v2`)
  - Each passage says why it ranked where it did.
- **Answers cite `[S1]`, `[S2]`.** Each source gives the file, page, slide, sheet or rows, the version, and whether the file has changed since it was indexed. A citation the assistant was never given is flagged.
- **Contradictions** between documents are stored, shown with every answer that uses them, and can be dismissed.
- **"Not in the documents"** when the best score is below `kb_min_relevance`.
- **Who may see what:** `[kb_access]` gives each assistant its workspaces. The filter is inside the SQL, not applied afterwards.
- **Damage:** `knowledge check` finds damage and `knowledge repair` rebuilds from the files.
- **Quality score:** `knowledge eval` scores hit rate, MRR, "not in documents" and leaks, and compares each run with the last one.
- **Three assistants:** `documents`, `research` and `tables`.

**Why:**
- **ChromaDB was tried and dropped (G84).** Installing it pulled in 77 packages, including a Kubernetes client and telemetry exporters, which breaks the SQLite-only and no-tracking rules. Vectors are stored in SQLite as bytes and compared with numpy.
- **Sentence-transformers runs locally.** The models are downloaded once with a command you run, then Hugging Face offline mode is forced on (G5).

**Show it:** `knowledge add`, `index`, `search`, `chat documents "How many leave days do I get?"`, `knowledge conflicts`, `scripts/demo_m6.py`, `docs/m6-output-testing.md`.

**If asked "where did the reference come from?":** the passages come from your own indexed files, stored in `kb_documents` and `kb_chunks` in `assistant.db`. The answer's `[S1]` points to a source entry naming the file and page. The original files are never changed.

### M7: LangGraph assistants and long-term memory

**Goal:** multi-step assistants that survive a restart and can be examined, plus a memory you control.

**Three assistants, each a LangGraph graph:**

| Assistant | Steps (graph) | Main points |
|---|---|---|
| **Meeting** | parse → analyse parts in parallel (`Send`) → gather → summarise → critique ⇄ revise → save | Every action has the speaker and their **exact quote**, checked against the transcript. A made-up claim is dropped into `unverified`. No date said means `due: null`. Running the same file again creates no duplicate tasks. A promise is followed across meetings until it is done. `/meetings/trends` shows recurring topics, slipping promises and owner changes |
| **Presentation** | gather sources → outline → write slides in parallel → collect → render → check ⇄ revise → save | **One HTML file** that works offline. Jinja2 templates, each extending the one before. The brand comes from a TOML file (colours, banned words, maximum bullets, logo). SVG charts are drawn **only from numbers found in the source**. An SVG title picture is generated |
| **Email** | screen → [understand ‖ related] in parallel → draft → check ⇄ revise | **Sensitive values are masked first** (`[CARD-1]`, `[PASSWORD-1]`), before storage or any model, and the originals are never kept. Phishing and "ignore previous instructions" text gets a warning. The draft replies in the sender's language mix. **It never sends** (`sent: false`) |

**The run system** (`workflows/runtime.py`):
- **Each run is an M4 job** running a graph. The LangGraph SQLite checkpointer saves after every step to `data/runs.db`, with `durability="sync"`.
- **Survives a restart:** the lease runs out, the job is taken back, and the graph continues from the last checkpoint. Finished steps are not redone.
- **You can examine and steer a run:**
  - `/steps` lists every checkpoint.
  - `/state` shows the full state at any step.
  - `/resume`, `/cancel`.
  - `/replay` from a step: a preview that saves nothing.
  - `/branch` changes the state at a step and runs on from there.
  - `/runs/compare` shows two runs side by side.
- **Partial failure:**
  - A failed part is retried once.
  - With 60 % or more of the parts working, the run ends `partial` and lists what is missing.
  - Below 60 %, the run stops: `retrying` if the cause is temporary (rate limit, no internet), `failed` if it is permanent (no key, no credit), and you can resume after fixing it.
- **Self-check:** at most 2 revisions (`wf_max_revisions`). Whatever is still wrong goes into `issues`.
- **Progress:** the live feed (topic `run`) shows queued, running, step, progress ("part 2 of 3"), retrying and finished.

**Long-term memory** (`services/memories.py`):
- **Learning:** after a conversation, the `memory.learn` job keeps only facts **quoted from your own words**.
- **Confidence:**
  - 1.0 when you added or confirmed the fact yourself
  - 0.9 when you stated it
  - 0.6 when it was inferred
  - Only active facts with confidence 0.5 or more reach the assistants. An inferred fact is marked "(inferred, not certain)".
- **Tidy**, nightly and on demand:
  - merges duplicates (only when the numbers match too)
  - settles conflicts: your own word wins, then the newer fact, otherwise it asks you (`needs_review`)
  - expires facts with `valid_until`
  - sets aside facts older than 180 days
  - flags facts your documents contradict
- **"Why do you believe this?"** gives the source, your quote, the confidence and its reason, what changed it, and its history.
- **Your control:**
  - list, confirm, correct
  - forget
  - **forget for good**: history and model logs are scrubbed, and a fingerprint blocks it from being learned again
  - **pause learning**

**Why:**
- **LangGraph:** the brief names it. It also gives checkpoints, time travel and parallel `Send` without our own engine.
- **The official SQLite checkpointer was added after asking you.** It keeps the "SQLite only" rule.
- **Quotes are checked in code**, so the model cannot invent who said what.
- **Masking happens before anything else**, so a card number can never reach a model or the database.

**Show it:** `docs/m7-output-testing.md` (laptop2, step by step) and `docs/m7-design.md`.

---

## 5. Security and privacy: how to prove each rule

| Claim | How to prove it |
|---|---|
| No secrets in git | `git log -p \| Select-String "sk-ant"` finds nothing. `.gitignore` lists `.env`, `config.toml`, `data/` and the seed data |
| Only LLM calls go online | `tests/test_llm_network.py`: a whole conversation with tools makes no network connection, and LangChain tracing is forced off. The M6 models run offline (`HF_HUB_OFFLINE=1`). The `/docs` page loads nothing from outside |
| Keys never leak | `tests/test_llm_secrets.py`. `GET /llm/providers` shows only `key_present: true/false`. Logs mask key-shaped text (`tests/test_redact.py`) |
| A missing key is a clear error | Start without `ANTHROPIC_API_KEY`: chat says `no_key`, and an M7 run ends `failed` with `error_kind: no_key` |
| Only this computer can call the API | `serve` binds to 127.0.0.1 only. Requests addressed to another host name are refused. Every `/api` call needs the token |
| Folders are limited | `tests/test_boundary.py`: `..`, links outside and hidden files are all refused with the same 404 |
| Email values are never stored | Search the `.db` files for a card number from the email: nothing is found (M7 output test, deliverable 3) |
| Forget for good really forgets | `DELETE /memories/{id}?forever=true`, then `/why` gives 404, and mentioning the fact again does not bring it back |

---

## 6. Running, testing and the seed data

### 6.1 Setup (either laptop)

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pip install -e .
copy config.example.toml config.toml        # then edit workspaces, user_name, seed_dir
.venv\Scripts\python -m assistant token     # put the output in .env as ASSISTANT_API_TOKEN=...
# add ANTHROPIC_API_KEY=... to .env
.venv\Scripts\python -m assistant check
.venv\Scripts\python -m assistant serve     # http://127.0.0.1:8765/docs
```

### 6.2 Tests

```powershell
.venv\Scripts\python -m pytest -q           # all tests: no internet, no key, no cost
.venv\Scripts\python -m pytest -m seed -v   # only the seed tests (needs seed_dir in config.toml)
```
Use `python -m pytest`, not plain `pytest`. It always uses this project's own venv (G24).

### 6.3 Seed data

- The seed folder holds the sample world: meeting transcripts, mail threads, brand files, documents, conversations, a profile.
- It is **not committed**, because it holds key-like strings (G23).
- `assistant seed check` verifies the folder.
- `assistant seed import --old-todo` loads its notes, tasks, events and conversations.

### 6.4 The two laptops

- This laptop builds and commits.
- Laptop2 cannot clone. It copies raw files from GitHub, or uses the one-paste bundles in `scripts/laptop2_mN_bundle.py` and the download lists in `scripts/laptop2_mN_download.txt`.
- The step-by-step manual checks are in `docs/m5-output-testing.md`, `m6-output-testing.md` and `m7-output-testing.md`.

---

## 7. Questions the evaluator may ask

### General

| Question | Answer |
|---|---|
| What does the project do? | A local, private assistant backend: tasks, calendar, notes, files, chat assistants, document Q&A, and multi-step assistants for meetings, presentations and emails. It is reached through a CLI and a local API |
| Why is there no user interface? | The brief asks for the backend and agent layer only. Any front end can use the local API |
| How is it structured? | In layers: API and CLI, then services, then repositories, then SQLite. The assistants call the same services through tools, so they follow the same rules |
| How did you handle the vague brief? | Every gap has a decision and a reason in `docs/gap-log.md` (127 entries). For example: what "delete" means, which settings are live, ChromaDB vs SQLite |
| How do you know earlier work still works? | The full suite runs after every milestone: 507 pass. The seed tests run the brief's scenarios on real sample data |
| Why do the tests not call Claude? | The brief says not to depend on a live LLM. The tests use scripted fake models (`llm/fake.py`, `tests/m7_helpers.py`), so they are free, fast and give the same result every time |

### M1 and M2

| Question | Answer |
|---|---|
| Which setting wins? | Defaults < config.toml < .env < environment variables < `--set`. One list; the last one wins |
| What if I make a typo in config.toml while it is running? | The edit is ignored, the old settings stay, and an error is logged |
| How are secrets kept out of logs? | Three layers in `redact.py`: sensitive field names, key-shaped text, and the values of known secrets |
| Why SQLite WAL? | Readers do not block the writer, and a crash never leaves half a transaction |
| Two edits to the same task at once? | Different fields are merged. The same field gives a conflict naming the field. Never last-write-wins |
| How do schema upgrades stay safe? | A backup first, Alembic migrations, a foreign-key check afterwards, and every migration can be downgraded |
| What happens when I delete a project? | Its tasks go to the trash with it. Notes and events stay. It can be undone for 30 days |

### M3 and M4

| Question | Answer |
|---|---|
| How is the API protected? | Bound to 127.0.0.1, a bearer token compared in constant time, a host check, rate and size limits |
| What stops the assistant reading any file? | Workspaces (`boundary.py`). Only listed folders; `..`, links outside and hidden files are refused, all with the same 404 |
| What if a client retries a POST? | With an `Idempotency-Key`, the repeat returns the first result and is not done again |
| What if the app crashes in the middle of a job? | The job's lease runs out after 60 s, and the next start takes the job back. A job that crashes every time ends up dead, not in a loop |
| Why not Celery or Redis? | The brief forbids them. A SQLite table with a one-statement claim and leases is enough |
| How does a weekly 10:00 meeting survive a clock change? | Repeats are calculated on the event's own wall clock and stored in UTC |

### M5

| Question | Answer |
|---|---|
| Why one gateway? | So nobody can skip retries, fallback, limits, recording or cost. LangChain agents also go through it (`chat_model.py`) |
| What happens on a rate limit? | Retries with growing waits (2 s, 4 s, 8 s…), then the next model in `llm_fallback_order` |
| What happens with no credit? | That provider's models are skipped and recorded as "skipped" |
| How is cost calculated? | Tokens × price from the catalog, with `Decimal`. Prices are stored with each try |
| Where is the API key? | Only in `.env` or the environment. Never in code, the database, logs or any response |
| How is "never on Fridays" enforced? | By the calendar code (`rules.py`), not only by the prompt, so a model mistake cannot break it |

### M6

| Question | Answer |
|---|---|
| How does search work? | Keyword (BM25) plus meaning (embeddings), merged by reciprocal rank fusion, then re-ranked by a cross-encoder |
| Why not ChromaDB? | It pulled in 77 packages, including Kubernetes and telemetry. Vectors are stored in SQLite and compared with numpy (G84) |
| Do the embeddings go online? | No. The models are downloaded once by your command, then offline mode is forced |
| Where did the answer's reference come from? | From the passages of your indexed files (`kb_chunks`). `[S1]` names the file and page, and says whether the file changed since it was indexed |
| What if the answer is not in the documents? | Below `kb_min_relevance` it says "not in the documents" and shows the closest passages as "not an answer" |
| Two documents disagree? | The contradiction is stored and shown with the answer, never resolved silently |
| How do you measure quality? | `knowledge eval` with a question set, scored and compared with the previous run |

### M7

| Question | Answer |
|---|---|
| What is LangGraph and why use it? | A library for building assistants as graphs of steps with shared state. It gives checkpoints after every step, parallel branches (`Send`), routing (`Command`), and time travel (replay and branch) |
| How does a run survive a restart? | It runs as an M4 job. Every step is checkpointed to `data/runs.db`. After a restart the lease runs out, the job is taken back, and the graph continues from the last checkpoint |
| What is the difference between replay and branch? | Replay re-runs from an old step with the same state, as a preview. Branch changes the state at that step (for example removes an action) and then runs on. Compare shows the difference |
| How do you stop the model inventing action items? | Every action must carry the speaker's exact quote. The code checks the quote against that speaker's own lines, and drops what fails into `unverified` |
| Why does a second run not create duplicate tasks? | Meetings and tasks get stable ids from the content. A repeat finds them already saved |
| How do the self-checks work? | A critique or check step lists problems. A revise step fixes them, at most 2 times, and the rest go into `issues` |
| How does the presentation stay offline? | The CSS, the SVG charts, the title picture and the logo are all embedded in one HTML file. A check makes sure nothing loads from outside |
| Why are the chart numbers trustworthy? | A chart is drawn only if its numbers appear in the cited source. Otherwise it is left out and `issues` says why |
| How is sensitive email data protected? | It is masked on arrival, before storage or any model, and the originals are never kept. The draft is checked to contain no masked values. Nothing is ever sent |
| What happens when one part fails? | It is retried once. With 60 % or more of the parts working the run is `partial`, and below that it stops (temporary: `retrying`, permanent: `failed`) |
| How does memory decide what to trust? | Confidence 1.0 / 0.9 / 0.6, only facts at 0.5 or more are used, and inferred facts are marked "not certain" |
| What if two memories conflict? | Your own word wins, then the newer fact. Otherwise it is marked `needs_review` and not used until you decide |
| Can the user make it forget? | Yes: forget, or forget for good. History and model logs are scrubbed, and a fingerprint blocks re-learning. Learning can also be paused |
| Why did you add `langgraph-checkpoint-sqlite`? | It is LangGraph's official SQLite checkpointer, so the "SQLite only" rule is kept. It was added after asking you, as the brief requires for extras |

---

## 8. Glossary

| Term | Meaning |
|---|---|
| API | A way for programs to talk to the app over HTTP (`/api/v2/...`) |
| Bearer token | The secret sent in `Authorization: Bearer ...` with every API call |
| Checkpoint | A saved snapshot of a run after a step, used to continue after a crash |
| Embedding | A list of numbers that stands for a text's meaning, so similar meanings are close together |
| ETag / If-Match | A record's version number, sent back so the server can spot an out-of-date edit |
| FTS5 / BM25 | SQLite's full-text search, and the formula it uses to score keyword matches |
| Gateway | The one module that calls language models |
| Idempotency-Key | A header that makes a retried write happen only once |
| Job / lease | A piece of background work / the time a worker holds it before others may take it back |
| LangGraph | A library for step-by-step assistants as graphs, with state and checkpoints |
| Migration | A script that changes the database's shape, with a way back |
| RAG | Retrieval-augmented generation: find relevant passages first, then let the model answer from them |
| Re-ranker (cross-encoder) | A model that scores how well a passage answers the question |
| RRULE | The standard way to write repeat rules, e.g. `FREQ=WEEKLY;BYDAY=MO` |
| `Send` | LangGraph's way to run the same step on many parts in parallel |
| SSE | Server-Sent Events: a live stream of messages over HTTP |
| WAL | SQLite's write-ahead log mode: safe and lets readers work during writes |
| Workspace | A folder you allowed the assistant to use |

---

## 9. One-page recap

- **What:** a private, local assistant backend. Python 3.12, FastAPI, SQLite, LangChain and LangGraph, Claude.
- **Rules kept:** local first; only Claude calls go online; SQLite only; one token; your own key with a clear error; no secrets in git; tests with fake models.
- **M1:** settings from 5 places, logs without secrets, a record of every run.
- **M2:** one SQLite file with history, restore, merge on conflict, search, trash and safe migrations.
- **M3:** a local API with a token, workspaces, safe retries, stale-edit checks, repeating events, limits, versions and hooks.
- **M4:** a job queue in SQLite with leases and retries; reminders, briefing, uploads, imports and a live feed.
- **M5:** one gateway with retries, fallback and exact cost; assistants with tools; keys never exposed.
- **M6:** local hybrid search with re-ranking, cited answers, contradictions, "not in documents", a quality score; ChromaDB dropped.
- **M7:** meeting, presentation and email graphs that survive restarts; examine, resume, replay, branch and compare; parallel parts with a partial-failure rule; at most 2 self-checks; memory with source, confidence, "why", tidy and forget for good.
- **Proof:** 507 tests pass; demo scripts; the output-testing guides; the gap log with 127 decisions.
