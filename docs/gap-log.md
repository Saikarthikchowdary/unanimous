# Gap log

| # | Milestone | Gap in the brief | Decision | Why |
|---|---|---|---|---|
| G1 | M1 | What is a "run"? | One start of the app / CLI / test session gets one run_id | Simple, and groups everything a single session did |
| G2 | M1 | Which settings can change live? | Only ones nothing "holds open" and that don't control access | Avoids half-switched state (e.g. DB connections still on old path) |
| G3 | M1 | How does an outside tool change settings? | Edit config.toml; app notices the change | Needs no API yet; M3 adds an endpoint |
| G4 | M6 | ChromaDB sends telemetry by default | Turn it off (anonymized_telemetry=False) | Ground rule: no usage tracking |
| G5 | M6 | sentence-transformers downloads a model | One-time download at setup, then HF_HUB_OFFLINE=1 | Ground rule: only LLM calls leave the machine |
| G6 | M5 | Only one provider key (Claude) | Fallback between Claude models; second provider built but disabled | Meets the requirement without a second paid key |
| G7 | All | Seed data not available on the dev machine yet | Tests use our own fixtures in tests/fixtures; demos read seed data from the `seed_dir` setting | Tests must not depend on real data; demos stay portable |
| G8 | All | Is seed data committed? | Decide after inspecting it (fake keys may trip GitHub secret scanning) | Avoid a blocked push or leaking key-like strings |