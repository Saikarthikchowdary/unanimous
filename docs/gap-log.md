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
| G8 | All | Is seed data committed? | Decide after inspecting it (fake keys may trip GitHub secret scanning) | Avoid a blocked push or leaking key-like strings |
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
