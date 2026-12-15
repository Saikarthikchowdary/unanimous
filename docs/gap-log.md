# Gap log

| # | Milestone | Gap in the brief | Decision | Why |
|---|---|---|---|---|
| G1 | M1 | What is a "run"? | One start of the app / CLI / test session gets one run_id | Simple, and groups everything a single session did |
| G2 | M1 | Which settings can change live? | Only ones nothing "holds open" and that don't control access | Avoids half-switched state (e.g. DB connections still on old path) |
| G3 | M1 | How does an outside tool change settings? | Edit config.toml; app notices the change | Needs no API yet; M3 adds an endpoint |
| G4 | M6 | ChromaDB sends telemetry by default | Turn it off (anonymized_telemetry=False) | Ground rule: no usage tracking |
| G5 | M6 | sentence-transformers downloads a model | One-time download at setup, then HF_HUB_OFFLINE=1 | Ground rule: only LLM calls leave the machine |
| G6 | M5 | Only one provider key (Claude) | Fallback between Claude models; second provider built but disabled | Meets the requirement without a second paid key |
| G7 | All | Seed data is on a second machine only | Normal tests use our own fixtures in tests/fixtures; seed tests (tests/seed/) read the folder named by `seed_dir` and are skipped where it is missing (see G25) | A clean checkout must pass anywhere; the seed machine still tests against real data |
| G8 | All | Is seed data committed? | No (see G23): `seed-data/` is git-ignored; each machine sets `seed_dir` | Seed files hold key-like strings and personal-looking data |
| G9 | M1 | Can secrets go in config.toml or on the command line? | No: refused with an error; secrets only in .env / environment | Keeps keys in one git-ignored place; avoids shell history; M5 requires keys from .env |
| G10 | M1 | What if a live edit to config.toml is invalid? | Ignore it, keep the old settings, log an error | A typo mid-month must not crash a running assistant |
| G11 | M1 | Library choices | Dropped pydantic-settings for plain pydantic + python-dotenv with our own merge; added tzdata | Precedence visible in one list; Windows has no timezone database |
| G12 | M1 | What does "cost" mean before any LLM exists? | `cost_usd` is on every entry, null when there is none; run summaries total it | M5 fills it in without changing the format |
| G13 | M1 | What may observability store? | Event names, status, timings, cost, short masked details; never message/note bodies or secrets; text cut to 300 chars | "Keep sensitive data out of what it stores" |
| G14 | M1 | Which date groups the run folders? | UTC date | Same rule as all stored times; avoids DST/travel ambiguity |
| G15 | M1 | How do old saved records stay readable? | schema_version on every model + step-by-step upgrade functions; newer-than-known versions refused clearly | "A note saved on the first day still has to open" |
| G16 | M2 | What does "delete" mean? | Two stages: trash (restorable for trash_days), then purge | Marcus's surprise when deleting a project must be undoable |
| G17 | M2 | What goes with a deleted project? | Its tasks; notes/events/memories are kept (unlinked on purge) | Tasks belong to the project; notes and events are the user's own writing / shared calendar |
| G18 | M2 | Which merge rule for two writers? | Field-level merge; same-field change is a conflict; stale save refused | Never lose an edit silently; no locks that a forgotten tab could hold |
| G19 | M2 | What is "old data nobody asked about"? | Finished tasks and idle conversations after retention_days; notes never expire by age | Expiring someone's notes would destroy their writing; finished/idle items are safe to tidy |
| G20 | M2 | Are messages editable? | No, append-only; no history needed | A conversation is a record of what was said |
| G21 | M2 | How do upgrades stay safe? | Automatic backup before every schema change; foreign keys off during, checked after | SQLite cannot run all DDL in one transaction; table rebuilds would fire cascades |
| G22 | M2 | Seed data loader | Built later as `assistant seed import [--old-todo]` (see G26, G28) | First deferred because the seed files were not on this machine |
| G23 | All | G8 resolved: is seed data committed? | No. `seed-data/` is git-ignored; each machine sets `seed_dir` in its own config.toml; `assistant seed check` verifies the folder against the guide's layout | Keeps fake keys away from GitHub secret scanning; works on machines with different user folders |
| G24 | All | Plain `pytest` ran another Python's pytest on the second laptop | README says `python -m pytest` | Always uses the venv's own pytest |
| G25 | All | Should tests use the real seed data? | Yes, as separate `seed`-marked tests in tests/seed/, skipped where the seed folder is missing | Seed guide asks for seed-based scenarios; the brief requires a clean checkout to pass without it |
| G26 | M1–M2 | Seed field names are undocumented | Tolerant importer (common spellings) that reports unknown shapes with file, record and keys | Lets the seed tests run on the seed machine without guessing silently |
| G27 | M1 | Key-like values sit inside ordinary text in the seed | Redaction also masks `name = value` / `name: value` secrets and AWS/GitHub/Slack key shapes | Seed guide: "treat key-like values as if they were real when you think about logs" |
| G28 | M2 | Importing the same seed twice | Stable ids derived from seed ids (uuid5): re-import finds existing records | Demos and tests can re-run safely |
| G29 | M3 | What may the API touch on disk? | Only named workspaces from config.toml; relative paths only; hidden files are outside | "Restrict it to my work folder, always"; the seed's hidden files hold key-like values |
| G30 | M3 | Should an outside path say "forbidden"? | No: outside, hidden and missing all answer the same 404; text-only problems (`..`, absolute) answer 422 | "Was I ever allowed to know it exists?" - a different answer would confirm it exists |
| G31 | M3 | "Documentation you can try out in the browser" vs "only LLM calls leave the machine" | Own `/docs` page (no CDN), strict Content-Security-Policy; `/openapi.json` for tools | FastAPI's Swagger UI downloads its JavaScript from the internet |
| G32 | M3 | Which file operations in M3? | List, read, write (atomic, ETag-protected); no delete/move until M8 | Destructive file actions need M8's dry-run and approvals |
| G33 | M3 | What is a clash? | Overlapping real (UTC) times; returned as a hint, never a refusal | Double-booking is sometimes on purpose; same clock time in two zones is not a clash |
| G34 | M3 | How are single occurrences named? | Original local start `YYYY-MM-DDTHH:MM` (like RFC 5545 RECURRENCE-ID); series changes clear exceptions | Stable name even after the occurrence is moved |
| G35 | M3 | Times skipped or repeated by clock changes | Skipped -> shifted forward; repeated -> the first one | RFC 5545 behaviour; same as Python zoneinfo fold=0 |
| G36 | M3 | Rate/size limit values and behaviour | 300 requests/minute per client (429 + Retry-After); 1024 KB body (413); both live settings | Generous for a person and their scripts; stops runaway loops; can be tightened without restart |
| G37 | M3 | Phase-out plan for API versions | v1 deprecated with Sunset 2027-06-30 and Link to v2; 410 after that; usage recorded per version | Scripts can notice in time; the user can see who still uses v1 |
| G38 | M3 | How do hooks reach local scripts? | Command from config.toml, JSON on stdin, no shell, secrets stripped, background, logged; one try (retries in M4) | Works with any language; cannot be added through the API |
| G39 | M3 | Which settings are live? (adds to G2) | rate_limit_per_minute and max_request_kb live; workspaces and hooks need a restart | Limits are safe to change any time; access and programs to run should change deliberately |
| G40 | M3 | Starlette warns that its test client prefers an httpx successor | Keep httpx (pinned), silence that one warning in pytest | Works fully today; revisit when upgrading |
| G41 | M3 | Date phrases ("next Friday") are in the seed guide but not the brief | Small rule-based parser that answers exactly or says "not understood", never guesses; LLM handles the rest in M5 | A wrong time is worse than asking again |
| G42 | M3 | "next Friday" | The Friday of next week (Monday-based); a date without a year = the nearest such date | Common usage; documented so it can be checked against the seed phrases |
| G43 | M3 | FastAPI now depends on `opentelemetry-api` | Allowed: the API package alone records and sends nothing; a test fails if an OpenTelemetry SDK or exporter is ever installed or configured | Ground rule "no usage tracking", made checkable |
| G44 | M2/M3 | Real seed: an event starts at a time that does not exist (02:30 New York on 8 March 2026), and the old to-do CSV writes due dates by hand (27/02/2026, 15-Mar, fri, Jul 2026) | Start/end are always compared in real (UTC) time. A non-existent start moves forward (G35) and the planned length is kept; reported as a NOTE. CSV dates: day order decided per file (day first unless the file proves otherwise); no year = nearest to 2 March 2026 (the guide only says "early March"); "fri" or "Jul 2026" are not exact days, so the task is imported without a due date, the text kept in its notes and a NOTE reported | Found by the real seed on laptop2. A zero-length event or a guessed due date would be silently wrong; nothing is dropped and nothing is invented |
