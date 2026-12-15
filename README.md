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

## Where to look when something goes wrong

```
data/
├── logs/assistant.log            JSON lines, one per log message, each with its run_id
└── runs/
    ├── latest.txt                path of the newest run folder
    └── <YYYY-MM-DD>/<run_id>/    one folder per run (dates are UTC)
        ├── run.json              when it started, which command, process id
        └── events.jsonl          what it did: ts, event, status, duration_ms, cost_usd, details
```

* `assistant runs` lists recent runs, newest first, with event, error and cost counts.
* A *run* is one start of the app (one CLI command, later one server start).
* Secrets and key-shaped text are masked (`***`) and long text is shortened before anything is written.

## Tests

```powershell
pytest            # no network, no API key, never touches data/ or your config
```

## Project layout

```
src/assistant/   settings.py, logging_setup.py, observability.py, redact.py, domain.py, bootstrap.py, cli.py
tests/           pytest tests (+ fixtures/)
docs/            per-milestone plan and design notes, gap log
```
