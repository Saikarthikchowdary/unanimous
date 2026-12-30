# Local Desktop Assistant: backend and agent layer

A local-first assistant service (no UI). All data stays on this machine; the only network
traffic is to the LLM provider you configure. Built milestone by milestone (see `docs/`).

## Setup (Windows, PowerShell)

Needs Python 3.12 and git.

```powershell
git clone <this repo> local-assistant
cd local-assistant
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
pip install -r requirements.txt
pip install -e .
Copy-Item config.example.toml config.toml
Copy-Item .env.example .env           # then put your ANTHROPIC_API_KEY in .env (needed from M5)
assistant check                        # validates settings and shows where each value came from
assistant knowledge download-models    # M6, once: the two local document models (~180 MB)
```

macOS/Linux: `python3.12 -m venv .venv && source .venv/bin/activate`, `cp` instead of `Copy-Item`.

## Configuration

Settings come from several places. **Later sources win:**

| Priority | Source | Use it for |
|---|---|---|
| 1 (lowest) | built-in defaults | nothing to do |
| 2 | `config.toml` | your everyday settings (copy from `config.example.toml`) |
| 3 | `.env` | secrets: `ANTHROPIC_API_KEY`, `ASSISTANT_API_TOKEN` |
| 4 | environment variables | `ASSISTANT_<NAME>`, e.g. `$env:ASSISTANT_LOG_LEVEL="DEBUG"` |
| 5 (highest) | `--set NAME=VALUE` | one run only, e.g. `assistant --set log_level=DEBUG check` |

* **Live settings** (`log_level`, `timezone`, `retention_days`) apply as soon as you save `config.toml`.
  Others (`data_dir`, `host`, `port`, the token) need a restart; the log says so if you change them.
  An invalid edit while running is ignored and logged; the previous settings stay.
* **Secrets** are only accepted from `.env` or environment variables, never from `config.toml` or `--set`.
* **Mistakes** are reported with the setting, the bad value and where it came from:
  `timezone = 'Asia/Kolkatta' (from config file): unknown time zone`.

### Moving your data (e.g. to an external drive)

Stop the assistant, move the whole `data` folder, set `data_dir = 'E:\assistant-data'` in `config.toml`
(single quotes keep Windows backslashes), start again. Nothing inside the folder stores absolute paths.

## Your data (M2)

Everything lives in one SQLite file, `data/assistant.db`. It is upgraded automatically when a new
release changes its shape, and a copy is saved to `data/backups/` first.

| Command | What it does |
|---|---|
| `assistant db status` | which schema version the database is at, and the latest one |
| `assistant db upgrade` | upgrade now (normally automatic), backup first |
| `assistant db downgrade 0001` | go back to an older schema, backup first |
| `assistant db backup` | make a manual copy in `data/backups/` |
| `assistant search kestrel uptime` | full-text search over notes, tasks and messages |
| `assistant retention rules` | how long data is kept, in plain words |
| `assistant retention preview` | what would be moved to the trash / deleted now, and what expires within 7 days |
| `assistant retention apply` | carry out the retention rules |

* **Deleting** moves things to the trash; they can be brought back for `trash_days` (default 30).
* **History:** every change keeps a snapshot; any earlier version can be restored (as a new version).
* **Two edits at once:** changes to different fields are merged; changes to the same field are refused
  with a conflict that names the field, so nothing is overwritten silently.
* What gets deleted with what is described in `docs/m2-design.md` ("Linking rules").

## Local API (M3)

```powershell
assistant token          # prints a random token; put it in .env as ASSISTANT_API_TOKEN=...
assistant serve          # http://127.0.0.1:8765 ; try it in the browser at http://127.0.0.1:8765/docs
```

* **Only this computer:** the server listens on 127.0.0.1 and refuses to start on any other address.
  Requests addressed to another host name are refused too.
* **Token:** every `/api/...` call needs `Authorization: Bearer <ASSISTANT_API_TOKEN>`.
  `/health`, `/api` and `/docs` need none and show no data. `/docs` loads nothing from the internet.
* **Workspaces:** the assistant may only touch the folders under `[workspaces]` in config.toml
  (see `config.example.toml`). Paths are relative to a workspace; hidden files (`.name`) are invisible.
* **Changing things:** read first, then send the `ETag` back as `If-Match`. An out-of-date copy is
  merged when it changed other fields, and refused (409) when it changed the same field.
* **Safe retries:** send an `Idempotency-Key` header with writes; a repeat is not carried out twice.
* **Repeating events:** `recurrence` is an RRULE (`FREQ=WEEKLY;BYDAY=MO`). Move or cancel one
  occurrence with `PUT`/`DELETE /api/v2/events/{id}/occurrences/{YYYY-MM-DDTHH:MM}`.
  Read the calendar with `GET /api/v2/events/occurrences?start=...&end=...`.
* **Limits:** `rate_limit_per_minute` (429 + Retry-After) and `max_request_kb` (413), both live.
* **Versions:** `/api/v2` is current; `/api/v1` still works until 30 June 2027 and says so in its headers.
* **Hooks:** `[[hooks]]` in config.toml run your own script when tasks/events change (JSON on stdin).
  `GET /api/v2/hooks/deliveries` shows what each script was told.
* **Errors** always look like `{"error": {"code", "message", "details", "request_id"}}`; the
  `request_id` is also in the `X-Request-ID` header and in the run record of that request.

Example (PowerShell):
```powershell
$h = @{ Authorization = "Bearer <your token>" }
Invoke-RestMethod http://127.0.0.1:8765/api/v2/tasks -Headers $h -Method Post -ContentType application/json -Body '{"title":"Send charter"}'
```
Rules and reasons: `docs/m3-design.md`.

## Background work, reminders, uploads and live updates (M4)

`assistant serve` also runs the background workers and the scheduler.

* **See everything at once:** `GET /api/v2/activity` (what runs, waits and fails; next reminders;
  uploads; unread notifications), then live updates from `GET /api/v2/feed` (Server-Sent Events)
  or the WebSocket `ws://127.0.0.1:8765/api/v2/ws` (send `{"type":"auth","token":"..."}` first).
* **Jobs:** `GET /api/v2/jobs`, `GET /api/v2/jobs/{id}` (every attempt and its error),
  `POST .../cancel`, `POST .../retry`. `GET /api/v2/jobs/kinds` shows each kind's priority, limit and
  what happens to work missed while the computer was off (run late, merged, or dropped).
* **Reminders:** `POST /api/v2/reminders {"title": "Call the bank", "when": "Monday at 7am"}`
  (or `"at"`, optional `"repeat": "FREQ=DAILY"`, `"floating": true` to follow you when you travel).
  Change one: `PATCH /api/v2/reminders/{id}` (title, note, `at`/`when`, `repeat`, or `{"enabled": false}` to pause).
  **Briefing:** `PUT /api/v2/briefing/schedule {"time": "07:30"}`; it waits in
  `GET /api/v2/notifications`. `GET /api/v2/briefing/stream` sends it word by word.
* **Uploads:** `POST /api/v2/uploads`, then `PUT` pieces with `Content-Range`; after a dropped
  connection `GET /api/v2/uploads/{id}` says where to continue. The content is checked before the
  file enters the workspace, and an existing file is never replaced.
* **Long imports:** `POST /api/v2/imports/calendar {"workspace": "work", "path": "partner.ics"}`
  can be cancelled and later retried; it continues where it stopped.

Rules and reasons: `docs/m4-design.md`.

## Assistants and language models (M5)

Put your key in `.env` (`ANTHROPIC_API_KEY=...`); nothing else is needed. Every model call goes
through one gateway that retries, falls back to other models, and records every try with its cost.

```powershell
assistant llm models                         # models, prices (US$ per million tokens), usable or not, * = default
assistant llm default claude-sonnet-5-5      # change the default (checked; --confirm for a stronger/dearer one)
assistant chat calendar "move my standup to 3pm"     # talk to an assistant: general, personal, calendar, tasks
assistant history                            # read conversations: no model, works offline
assistant llm usage --by day                 # where the money went;  --explain: the costliest turns and why
```

* **API:** `POST /api/v2/assistants/{name}/chat {"message", "conversation_id"}` (or `.../chat/stream`
  for Server-Sent Events, or the WebSocket source `"chat"`). The reply says which model answered and
  why, what it changed, and what it cost. `GET /api/v2/conversations/{id}` reads it back offline.
* **Models:** `GET /api/v2/llm/providers` and `/llm/models`; add or re-price with `POST`/`PATCH`;
  `PUT /api/v2/llm/default-model {"model", "confirm"}`. An unavailable model is refused; a stronger or
  dearer one answers 409 until you send `confirm: true`. One assistant can have its own model:
  `PUT /api/v2/assistants/{name}/model`.
* **When things fail:** retries, waits, which failures fall back, and the fallback order are the
  `llm_*` settings in `config.toml` (live; see `config.example.toml`). When every option is used up
  the answer is 503 `llm_unavailable` listing every try.
* **Cost:** `GET /api/v2/llm/usage?group_by=model|assistant|day|prompt_version`,
  `GET /api/v2/llm/usage/explain`, and `GET /api/v2/llm/requests/{id}` (input, output, each try).
* **Memory and rules:** tell an assistant "I prefer short answers" or "never schedule anything on
  Fridays"; see them at `GET /api/v2/memories`. Scheduling rules are enforced by the calendar itself.
* **Prompts:** `GET /api/v2/assistants/prompts` compares prompt versions on thumbs up/down
  (`POST /api/v2/messages/{id}/feedback`) and cost. A file in `data/prompts/<name>.md` replaces a
  built-in prompt.
* **Keys** are never stored, logged or returned: providers only say `key_present`.
* **A company AI gateway** (one key, one address, OpenAI format, model names like
  `@anthropic/claude-opus-5-5`): uncomment `[llm_gateway]` at the end of `config.toml` with its
  `base_url` and `models`, put its key in `.env` as `LLM_GATEWAY_API_KEY=...`, point
  `llm_summary_model` and `llm_fallback_order` at gateway models, and restart. The models join the
  catalog with the matching Claude prices; with no `ANTHROPIC_API_KEY` the default model moves to
  the gateway's copy (`assistant llm models` shows it).

Rules and reasons: `docs/m5-design.md`.

## Documents: search, sources, contradictions (M6)

The assistant answers from your own files, with sources, only from folders you allowed. Everything
runs on this computer: two small local models (meaning search and re-ranking) are downloaded once,
and after that the app never goes online for documents (Hugging Face offline mode is forced on).

```powershell
assistant knowledge download-models                     # once (the only step that downloads)
assistant knowledge add work --workspace work --exclude accountant   # a folder inside a workspace
assistant knowledge index work                          # only what changed; --full reads everything
assistant knowledge status                              # documents, unusable files and why, pending changes
assistant knowledge search how many leave days          # passages + why each ranked where it did
assistant chat documents "How many leave days do I get?"    # documents, research or tables
assistant knowledge conflicts                           # possible contradictions between documents
assistant knowledge check ; assistant knowledge repair  # find damage; rebuild from the files
assistant knowledge eval tests/seed/m6_questions.json --label "baseline"   # the tracked quality score
```

* **How search works:** keyword search (SQLite FTS5, BM25) and meaning search (embeddings) are
  merged (reciprocal rank fusion), then a cross-encoder re-ranks them. Each passage says its rank at
  every step (`why`). Below `kb_min_relevance` the answer is "not in the documents".
* **Who may see what:** `[kb_access]` in config.toml gives each assistant its workspaces; folders
  left out with `--exclude` are never even listed.
* **Answers** cite `[S1]`, `[S2]`; the reply's `sources` name the file and page, slide, sheet or rows,
  with the version and whether the file changed since it was indexed. Contradictions come with the
  answer, never silently resolved. A citation the assistant was never given is flagged.
* **API:** `/api/v2/knowledge/...`: sources (add, change, remove, `index` as a background job,
  `pending`), `documents`, `search?q=&assistant=`, `conflicts` (+ dismiss), `status`, `check`,
  `repair`, `eval` and `eval/runs`.

Rules and reasons: `docs/m6-design.md`; manual checks: `docs/m6-output-testing.md`.

## Multi-step assistants and long-term memory (M7)

Three assistants run as LangGraph graphs in the background, as `workflow.run` jobs. Each step is checkpointed in `data/runs.db`, so a run survives a restart and continues from its last step:

- **meeting:** a transcript becomes a summary, decisions, and action items with who said it (quote-checked). These become tasks, and the promises are followed across meetings until closed. Trends: `GET /api/v2/meetings/trends`.
- **presentation:** a topic, document or file becomes ONE self-contained HTML file, in the brand's style (`data/brands/<name>.toml`), with SVG charts drawn only from source numbers.
- **email:** a summary, the asks, proposed actions and a draft reply. Sensitive values are masked before anything sees them, and nothing is ever sent.

Start one with `POST /api/v2/runs {"kind": "meeting", "input": {...}}`. You can then examine it (`/runs/{id}/steps`, `/state`), resume, cancel, replay or branch it from any step, and compare two runs (`/runs/compare`). Follow progress on the feed (topic `run`).

Memory learns from your conversations. Every fact keeps its source, your words, a confidence and the reason for it. Ask `GET /api/v2/memories/{id}/why`, or ask an assistant "why do you think…". A nightly tidy merges duplicates, settles conflicts, expires old facts and flags facts your documents contradict. You can confirm, correct, forget, forget for good (`DELETE /memories/{id}?forever=true`) or pause learning (`PUT /memories/learning`). Set `user_name` in config.toml.

Details: `docs/m7-design.md`. Decisions: `docs/gap-log.md` G102–G127.

## The user interface (Lumi)

A web app in `frontend/` (React + TypeScript). Start the backend, then `cd frontend`, `npm install`, `npm run dev`, and open http://127.0.0.1:5173. Connect with `127.0.0.1:8765` and your API token. The UI calls nothing but your backend. Built so far: connection, settings (UI M1); tasks, notes, history, trash and the "changed elsewhere" screen (UI M2); calendar (month/week/day, repeats, time zones, clock changes) and allowed folders with a file browser (UI M3); chat with streaming replies and Stop, the jobs queue, reminders, the daily briefing, missed work and resumable uploads (UI M4); chat with each assistant, cards of what it changed, safe Markdown, the Models screen and Usage & cost with every try (UI M5); documents: indexing folders with progress and repair, answers with marked sources, contradictions side by side, and a tracked quality score (UI M6); runs as a timeline with parallel parts, resume, replay with another model, branch and compare, meeting notes with tasks and trends, the presentation in a sealed frame, email drafts that are never sent, and memory with "why do you know this?" (UI M7); approvals with a countdown, dry run, rules you can test, a verifiable audit log, hidden personal details, alerts, and export or erase of your data (UI M8). Details: `frontend/README.md`; milestone notes and decisions: `docs/ui/`.

## Demonstrations

```powershell
python scripts/demo_m2.py     # Marcus's year: upgrade, history/restore, search, merge/conflict, delete, retention
python scripts/demo_m3.py     # Aisha: token, retries, weekly meeting + clock change, clash, stale tab, folders, hooks, v1
python scripts/demo_m4.py     # Lena: stopped answer, flaky upload, disguised file, cancelled import, weekend away
python scripts/demo_m5.py     # Diego: preferences, "the report", never Fridays, flaky provider, no credit, train, costs
python scripts/demo_m6.py     # Hannah: research folder, versions, copies, conflicts, half answers, crash, damage, score
python scripts/process_vs_thread.py   # why heavy pure-Python steps belong in another process
```
Demos use a temporary folder and never touch your `data/`.

## Where to look when something goes wrong

```
data/
├── assistant.db                  the database (+ -wal / -shm helper files while running)
├── backups/                      copies taken before every schema change
├── logs/assistant.log            JSON lines, one per log message, each with its run_id
└── runs/
    ├── latest.txt                path of the newest run folder
    └── <YYYY-MM-DD>/<run_id>/    one folder per run (dates are UTC)
        ├── run.json              when it started, which command, process id
        └── events.jsonl          what it did: ts, event, status, duration_ms, cost_usd, details
```

* `assistant runs` lists recent runs, newest first, with event, error and cost counts.
* A *run* is one start of the app (one CLI command, or one `assistant serve`).
* Every API request is one `http.request` entry in its server run: route, status, duration, request id.
* Secrets and key-shaped text are masked (`***`) and long text is shortened before anything is written.

## Tests

```powershell
python -m pytest  # no network, no API key, never touches data/ or your config
```
M5 tests use scripted models (`assistant/llm/fake.py`): no live model is ever called, even when a
key is in `.env` (tests read keys from an empty file). M6 tests use small fake document models;
one test uses the real ones and is skipped until `knowledge download-models` has been run.
Use `python -m pytest` rather than plain `pytest`: it always runs the pytest inside this
project's venv, even if another Python on the machine has its own pytest on the PATH.

### Seed tests (real sample data)

Tests in `tests/seed/` use the seed data (Meera Iyer's world). They run only on a machine where
`seed_dir` in `config.toml` points at the seed folder, and are skipped elsewhere.

```powershell
python -m pytest -m seed -v       # only the seed tests
assistant seed check              # is seed_dir pointing at a complete seed folder?
assistant seed import --old-todo  # load seed notes/tasks/events/conversations into your database
```
If `test_import_has_no_problems` fails, its message lists the file, record and keys it could not
read. See `docs/seed-tests.md` for what each milestone tests with the seed.

## Project layout

```
src/assistant/   settings.py, logging_setup.py, observability.py, redact.py, domain.py, bootstrap.py, cli.py, seed.py
                 boundary.py (workspaces), recurrence.py, ics.py, timephrases.py, hooks.py
                 M4: clock.py, progress.py (live feed), cache.py, filecheck.py (upload content check)
  storage/       db.py, models.py, repository.py, search.py, retention.py, migrate.py, migrations/,
                 idempotency.py, hooklog.py; M4: jobs.py (queue), schedules.py (+ notifications), uploads.py
                 M5: llm.py (catalog, usage records, feedback, summaries, prompt versions)
                 M6: knowledge.py (sources, documents, passages, vectors, keyword index, conflicts, scores)
  jobs/          M4: kinds.py, handlers.py, worker.py (work limiter), scheduler.py, system.py, context.py
  services/      tasks.py, calendar.py, notes.py, files.py, records.py, container.py, errors.py; M5: memories.py
                 M4: schedules.py (reminders, briefing), briefing.py, uploads.py
  api/           FastAPI app: __init__.py (create_app), routes/, schemas.py, errors.py, security.py, versions.py
                 M4: streams.py (SSE, WebSocket), routes/background.py; M5: routes/llm.py; M6: routes/knowledge.py
  llm/           M5: gateway.py (retries, fallback, records), catalog.py, providers.py, errors.py, pricing.py,
                 keys.py, chat_model.py (LangChain model -> gateway), usage.py, fake.py (scripted models)
  assistants/    M5: service.py (one turn), tools.py, context.py (shortening), rules.py, prompts.py, prompts/*.md
                 M6: knowledge_tools.py (search, read, conflicts, tables)
  knowledge/     M6: service.py, parsers.py (formats), chunking.py (passages, versions), indexer.py,
                 retrieval.py (hybrid + re-rank), conflicts.py, tables.py, evaluate.py, models.py, download.py
scripts/         demonstration scripts
tests/           pytest tests (+ fixtures/, seed/ = real seed data tests)
docs/            per-milestone plan and design notes, gap log
```
