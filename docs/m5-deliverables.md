# M5 deliverables: check them yourself

Each M5 deliverable from the brief is listed below with a command you can run and what you should see.
Nothing here calls a live model, costs money or touches your real `data/` folder.

Run everything in **PowerShell** from the project folder, with the virtual environment active
(`.venv\Scripts\activate`).

## Step 0: set up a throwaway folder (once)

Copy and paste these four lines. They create a temporary data folder and two pretend secrets files:
- `nokey.env` has no LLM key.
- `fakekey.env` has a made-up key, used to prove the key never shows up anywhere.

```powershell
$d = "$env:TEMP\m5check"; Remove-Item -Recurse -Force $d -ErrorAction SilentlyContinue; New-Item -ItemType Directory $d | Out-Null
"ASSISTANT_API_TOKEN=tok-0123456789abcdef0123" | Set-Content -Encoding ascii "$d\nokey.env"
"ANTHROPIC_API_KEY=sk-ant-FAKE-CHECK-7777`nASSISTANT_API_TOKEN=tok-0123456789abcdef0123" | Set-Content -Encoding ascii "$d\fakekey.env"
$N = "--env-file", "$d\nokey.env", "--set", "data_dir=$d\data"; $F = "--env-file", "$d\fakekey.env", "--set", "data_dir=$d\data"
python -m assistant @N db upgrade
```

The last line should print: `upgraded to 0005` (or `up to date (0005)`).

---

## 1. One gateway, keys only from `.env` and never shown

| What the brief asks | How to check | What you should see |
|---|---|---|
| Keys come from `.env` only | `python -m assistant @F check` | The last line says `anthropic_api_key  set  .env file`. It says **set**, never the key itself. |
| Key never in output, logs or database | `python -m assistant @F llm models > "$d\out.txt"; python -m assistant @F check >> "$d\out.txt"; Get-ChildItem $d -Recurse -File -Exclude *.env \| Select-String "FAKE-CHECK-7777" -SimpleMatch` | **Nothing printed.** If any line appears, the key leaked. To prove the search works, run `Get-ChildItem $d -Recurse -File -Include *.env \| Select-String "FAKE-CHECK-7777" -SimpleMatch`: it finds the key only in `fakekey.env`, where you put it. |
| Key never in code or git history | `git log -p --all \| Select-String "sk-ant-" -SimpleMatch` | Nothing, or only `.env.example` lines with placeholder text. |
| Only LLM calls leave the machine | `python -m pytest -q tests/test_llm_network.py` | `3 passed`. These tests block sockets, keep LangSmith tracing off and scan the source for other network calls. |

## 2. Models, providers and prices

| What the brief asks | How to check | What you should see |
|---|---|---|
| List providers and models with prices | `python -m assistant @N llm models` | 4 Claude models with tier and `in $… out $… per M`. `*` marks the default. Each one says `ANTHROPIC_API_KEY is not set`. |
| Add or update models | API only: `POST /api/v2/llm/models`, `PATCH /api/v2/llm/models/{name}` (see the README). Shown in the demo, step 1. | The demo lists `fake-big`, `fake-mid` and `fake-small` added at runtime, with prices. |

## 3. Default model and the checks when it changes

| What the brief asks | How to check | What you should see |
|---|---|---|
| A default model | `python -m assistant @N llm default` | `claude-opus-5-5` |
| Stopped if unavailable | `python -m assistant @N llm default claude-haiku-5-5` | `cannot use claude-haiku-5-5: ANTHROPIC_API_KEY is not set`, and nothing changes. |
| Stopped if unknown | `python -m assistant @N llm default nope-model` | `'nope-model' is not in the catalog` |
| Warned if stronger or dearer | `python scripts/demo_m5.py`, step 12 | `409 please confirm: fake-big is a stronger model ... costs 40.0 times as much`. Re-sending with `--confirm` (CLI) or `"confirm": true` (API) goes ahead. |

## 4. Retry, fallback and the "everything failed" error

| What the brief asks | How to check | What you should see |
|---|---|---|
| Retry and fallback, controlled by settings | `python scripts/demo_m5.py`, step 7 | try 1 `timeout`, try 2 `bad_response`, try 3 `rate_limit`, then try 4 on `fake-mid` succeeds. The waits are 2s and 4s (doubling). |
| Fallback to another provider | Demo, step 8 | Credit runs out at `fakeco`, and `otherco` (`fake-small`) answers. |
| The settings are changeable | `python -m assistant @N check` | `llm_max_retries`, `llm_retry_wait_seconds`, `llm_retry_on`, `llm_fallback_on`, `llm_fallback_order`: all marked **live**. Try `python -m assistant @N --set llm_max_retries=0 check`. |
| A clear error when all options are used up | `python -m assistant @N chat general hello` | `No model could answer after 3 tries on 3 model(s) (claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5); failures: no_key. The API key is missing ...`, then one line per try. |

## 5. Every request recorded, with tokens and cost

| What the brief asks | How to check | What you should see |
|---|---|---|
| Failed tries recorded too | `python -m assistant @N llm usage` (after the chat in section 4) | `1 request(s) (1 failed), 3 tr(ies) (0 failed, 3 skipped)`. "Skipped" means the model was never contacted, here because there is no key. |
| One way to see the total cost | Same command, or demo step 11 | `total $…` and a line per model |
| Why some turns cost so much | `python -m assistant @N llm usage --explain`, or demo step 11 | The costliest turns, each with reasons (tool rounds, history size, a cheaper model that could have answered). |
| Group the totals other ways | `python -m assistant @N llm usage --by assistant` (also `provider`, `purpose`, `day`, `prompt_version`) | Totals per group |

## 6. Assistants that act through the services

| What the brief asks | How to check | What you should see |
|---|---|---|
| general, personal, calendar, tasks | `python scripts/demo_m5.py`, steps 2–6 | Remembers "short answers". Moves the standup. Asks *which* "report" when 3 match. Undoes the move when Diego changes his mind. Refuses Friday because of the rule. |
| Conversations readable offline | `python -m assistant @N history`, then `python -m assistant @N history <id from the first command>` | Your `hello` message is there, although no model ever answered. |
| Picks up after a restart | Run the `chat` command again with `--conversation <id>`, then run `history <id>` | Both messages are in the same conversation. Everything is in SQLite, so a restart loses nothing. |
| Prompt versions compared | Demo, step 10 | Two prompt versions, each with thumbs up/down and cost per turn |

## 7. Automated tests with no live model

```powershell
python -m pytest -q tests/test_llm_gateway.py tests/test_llm_catalog.py tests/test_llm_cost.py tests/test_llm_secrets.py tests/test_llm_network.py tests/test_assistants.py
python -m pytest -v -rs -s tests/seed/test_m5_seed.py
```

| What the brief asks the tests to cover | File |
|---|---|
| Fallback and retry | `test_llm_gateway.py` |
| The exhausted-fallback error | `test_llm_gateway.py` |
| Checks and warnings when the default changes | `test_llm_catalog.py` |
| Cost calculation and the total | `test_llm_cost.py` |
| Keys never in responses or logs | `test_llm_secrets.py` |

## Plan ("Before you code")

The one-page plan is in `docs/m5-plan.md`. The design is in `docs/m5-design.md`. The gaps filled are G65–G82 in `docs/gap-log.md`.

## Clean up

```powershell
Remove-Item -Recurse -Force "$env:TEMP\m5check"
```
