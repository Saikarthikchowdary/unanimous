# M1 Plan — Foundation and Python core

## What M1 must give later milestones
Settings, shared domain terms, safe logging, the observability recorder, a test suite.

## Decisions
1. **Settings order (lowest → highest wins):**
   built-in defaults → `config.toml` → `.env` file → real environment variables → command-line overrides.
   Rule of thumb: the closer a value is to "this exact run", the more it wins.
2. **Live vs restart settings:**
   - Live (safe to change while running): log level, retention days, rate limits, default timezone, default model.
   - Restart-required: data folder, database path, host/port, API token.
   Rule: if something is *held open* (a file, a database connection, a network socket) or decides *who is allowed in*, changing it live is unsafe.
3. **Live reload mechanism:** the app checks `config.toml`'s modified-time when settings are read; if it changed, it re-validates. A bad new file is rejected and the old settings stay (with a clear log message).
4. **Data folder:** one setting `data_dir` (default `./data`). Everything (db, logs, runs, uploads) lives under it and is stored as *relative* paths, so moving the folder to an external drive only needs `data_dir` changed.
5. **Time:** everything stored in UTC, shown in the user's timezone (default `Asia/Kolkata`).
6. **Observability:** a "run" = one start of the app (server, CLI command, or test session). Layout:
   `data/runs/<YYYY-MM-DD>/<run_id>/events.jsonl` — one JSON line per event with
   `ts, run_id, event, status, duration_ms, cost_usd, details`. Sensitive keys are masked before writing.
7. **Domain models carry a `schema_version`** so data saved by an older release can be upgraded when it is loaded.

## Risks
- Secrets leaking into logs or git → masking + `.gitignore` before the first commit + a test that greps logs for a fake key.
- A typo in config crashing the app with an unreadable error → validation with a message naming the setting, the bad value and what is allowed.
- Timezone bugs around midnight/DST → UTC storage + tests at day boundaries.
- Live reload half-applying a bad config → validate the whole file first, swap all at once.

## Assumptions
- Single user, single machine, Windows first (paths tested on Windows).
- Seed data is fictional and may be committed (to confirm after inspecting it).
- No LLM in M1, so `cost_usd` exists but is empty until M5.

## Gaps in the brief (see gap-log.md)
- What a "run" is. → one app start.
- Which settings are "safe" to change live. → rule in decision 2.
- How "a tool of her own" changes settings. → by editing `config.toml` (an API endpoint comes in M3).
- What "cost" means before any LLM exists. → nullable field.

## Done when
- `pytest` passes from a clean checkout with no network.
- A mistyped setting gives a one-line error naming the setting.
- Changing `log_level` in `config.toml` takes effect without restart; changing `data_dir` does not and says so.
- A fake API key never appears in any log or run file (test).
- The README alone is enough for a newcomer to set up and run tests.
## Seed items used
Chosen from the Seed Data Guide's M1 row; tests in `tests/seed/test_m1_seed.py` (see `docs/seed-tests.md`).
| Seed item | Situation | Expected behaviour (decided before testing) |
|---|---|---|
| whole seed folder | is it the folder the guide describes? | `assistant seed check` lists every expected item as ok |
| `samples/text-snippets-mixed.txt` | odd characters, long pasted text | every line comes back unchanged from a saved note and from the log file (only invisible control characters removed); a 20x paste is kept whole; run records stay short |
| secret-looking values anywhere in the seed | Tomas borrows the laptop | never appear in logs or run records (masked as `***`) |
| `profile/settings-profiles.json` | Priya's typo | a profile either loads or fails with an error that names the setting |
| `profile/profile.json` | what "normal" is for Meera | her time zone is accepted by the settings |
| `notes/notes.json` | a note saved on day one still opens | notes in the release-1 shape upgrade and open |
