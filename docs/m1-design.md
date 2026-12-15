# M1 Design note — Foundation and Python core

## What was built and why

| Requirement | Where | Decision |
|---|---|---|
| Reproducible setup, secrets/data out of git | README, `.gitignore`, `requirements.txt`, `pyproject.toml` | venv + pip + pinned versions; `src/` layout installed with `pip install -e .`; `.env`, `config.toml`, `data/` ignored from the first commit |
| Settings from several sources, clear winner | `settings.py` `_merge_layers` | defaults < config.toml < .env < env vars < `--set`; the order is one list, last writer wins |
| Clear error on a wrong setting | `settings.py` `_read_toml`, `_explain` | unknown names refused with a "did you mean"; bad values reported with name, value, source; secrets shown as `***` |
| Change settings without restart | `SettingsStore.get/reload` | file modified-time checked on every read; only `LIVE_SETTINGS` apply live; others logged as "need a restart"; invalid edits ignored |
| User-chosen data location | `Settings.data_dir` + derived paths | db, logs and runs are all computed from `data_dir` |
| Logging without sensitive data | `logging_setup.py`, `redact.py` | console text for people, rotating JSON file for tools; three masking layers (sensitive names, key-shaped text, registered secret values) |
| Observability system | `observability.py` | one global `Recorder`; `runs/<UTC date>/<run_id>/run.json + events.jsonl`; every entry has ts, run_id, event, status, duration_ms, cost_usd, details; `track()` times work and records failures |
| Shared project terms, models that change | `domain.py` | `Note`, `Task`, `Event`, `TaskStatus`, `Priority`; UTC-only aware times; `schema_version` + upgrade steps |
| Initial test suite | `tests/` | 43 tests, no network, isolated temp folders |

Stretch goals done: per-run overrides (`--set`), logs for people and tools, `latest.txt` + `assistant runs` + README section so newcomers find the run records.

## Alternatives rejected

* **pydantic-settings**: precedence hidden inside the library and awkward to point at a runtime config path; our own 10-line merge is easier to explain and test.
* **File watcher thread (watchdog)**: extra dependency and threading for no real gain in a single-user app; checking mtime on read is enough.
* **External observability tools (OpenTelemetry, Langfuse...)**: forbidden by the brief and send data off the machine.
* **One big log file as "observability"**: harder to find "everything from one run"; a folder per run answers that directly.
* **Storing local times**: ambiguous at DST changes and when travelling; UTC storage + display conversion avoids both.

## Known limits (accepted for M1)

* Live reload happens when settings are read (`get_settings()`), not instantly on file save. The M3 server reads settings on every request, so in practice it is immediate.
* Run folders are grouped by UTC date, so a run started at 01:00 IST appears under the previous day. Documented in the README.
* Domain models are plain dataclasses; M2 maps them to database tables.
