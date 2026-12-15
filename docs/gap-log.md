# Gap log

| # | Milestone | Gap in the brief | Decision | Why |
|---|---|---|---|---|
| G1 | M1 | What is a "run"? | One start of the app / CLI / test session gets one run_id | Simple, and groups everything a single session did |
| G2 | M1 | Which settings can change live? | Only ones nothing "holds open" and that don't control access | Avoids half-switched state (e.g. DB connections still on old path) |
| G3 | M1 | How does an outside tool change settings? | Edit config.toml; app notices the change | Needs no API yet; M3 adds an endpoint |
| G4 | M6 | ChromaDB sends telemetry by default | Turn it off (anonymized_telemetry=False) | Ground rule: no usage tracking |
| G5 | M6 | sentence-transformers downloads a model | One-time download at setup, then HF_HUB_OFFLINE=1 | Ground rule: only LLM calls leave the machine |
| G6 | M5 | Only one provider key (Claude) | Fallback between Claude models; second provider built but disabled | Meets the requirement without a second paid key |
| G7 | All | Seed data is on a second machine only | Normal tests use our own fixtures in tests/fixtures; seed tests (tests/seed/) read the folder named by `seed_dir` and are skipped where it is missing | A clean checkout must pass anywhere; the seed machine still tests against real data |
| G8 | All | Is seed data committed? | No: `seed-data/` is git-ignored; each machine sets `seed_dir` in its own config.toml | Seed files hold key-like strings and personal-looking data; keeps the repository clean |
| G9 | M1 | Can secrets go in config.toml or on the command line? | No: refused with an error; secrets only in .env / environment | Keeps keys in one git-ignored place; avoids shell history; M5 requires keys from .env |
| G10 | M1 | What if a live edit to config.toml is invalid? | Ignore it, keep the old settings, log an error | A typo mid-month must not crash a running assistant |
| G11 | M1 | Library choices | Dropped pydantic-settings for plain pydantic + python-dotenv with our own merge; added tzdata | Precedence visible in one list; Windows has no timezone database |
| G12 | M1 | What does "cost" mean before any LLM exists? | `cost_usd` is on every entry, null when there is none; run summaries total it | M5 fills it in without changing the format |
| G13 | M1 | What may observability store? | Event names, status, timings, cost, short masked details; never message/note bodies or secrets; text cut to 300 chars | "Keep sensitive data out of what it stores" |
| G14 | M1 | Which date groups the run folders? | UTC date | Same rule as all stored times; avoids DST/travel ambiguity |
| G15 | M1 | How do old saved records stay readable? | schema_version on every model + step-by-step upgrade functions; newer-than-known versions refused clearly | "A note saved on the first day still has to open" |
| G16 | M1 | Is the seed folder complete on this machine? | `assistant seed check` compares it with the guide's folder structure and names missing items; `assistant check` shows a one-line status | A wrong path fails clearly instead of tests silently skipping |
| G17 | M1 | Plain `pytest` failed on the second laptop (another Python's pytest on PATH) | Document `python -m pytest` | Always runs the venv's pytest |
| G18 | M1 | Seed field names are undocumented | Seed readers accept common spellings (title/name/subject, body/content/text) | Tests do not break on a harmless naming difference |
| G19 | M1 | Key-like values sit inside ordinary seed text ("api_key = ...") | Redaction also masks `name = value` / `name: value` secrets and AWS/GitHub/Slack key shapes | Seed guide: treat key-like values as if they were real when you think about logs |
