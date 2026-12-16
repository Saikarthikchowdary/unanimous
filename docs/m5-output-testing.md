# M5 output testing: each deliverable in the brief, checked by hand

This guide follows the brief's **"What you must deliver"** list for M5 in the same order, then Diego's scenario.
For each item it gives the command to run and the output you should see.

- **Where:** PowerShell, inside the **project folder**. Steps with a live model use your real key in `.env`.
- **Cost:** live steps use Claude Haiku 5.5, about $0.001 per message. Steps marked **(free)** do not call a model.
- **Background:** on the CLI, a message ending "Send the same request again with confirm=true" means: add `--confirm` to the command.

---

## 0. Setup (do this first, every time you open a terminal)

```powershell
cd "C:\Users\gsaikarthik\OneDrive - Deloitte (O365D)\Desktop\HU\1.Python\Local Assistant\hu-python-genai-final-assignment-gsaikarthik_-1797337496554"
.venv\Scripts\activate
pwd
python -m assistant llm models
```

**Expect:**
- `pwd` prints the `hu-python-genai-final-...` folder. If not, `.env` will not be found.
- The 4 Claude models end in **ok**. If they say "ANTHROPIC_API_KEY is not set", you are in the wrong folder or `.env` is not saved.

Make the cheapest model the default, so the live tests cost almost nothing **(free)**:
```powershell
python -m assistant llm default claude-haiku-5-5
```

---

## Deliverable 1: one gateway; keys only from `.env`, never in code, database, logs or any endpoint

**1a. The key is read from `.env` and shown only as "set" (free)**
```powershell
python -m assistant check | Select-String anthropic_api_key
```
**Expect:** `anthropic_api_key   set   .env file`. It says set, never the key itself.

**1b. Every model call goes through the one gateway (live)**
```powershell
python -m assistant chat general "Say hello in five words."
```
**Expect:** a short reply, then a line `[claude-haiku-5-5, $0.000…, conversation <id>]`.

**1c. After real calls, the key is nowhere in the database, logs or run records (free)**

This prints only **True** or **False**, never the key:
```powershell
$k = ((Get-Content .env | Select-String '^ANTHROPIC_API_KEY=').Line -split '=',2)[1].Trim(); "key found in data folder: " + [bool](Get-ChildItem data -Recurse -File | Select-String -SimpleMatch $k -List)
```
**Expect:** `key found in data folder: False`.

**1d. The key is not in the code or git history (free)**
```powershell
git log -p --all | Select-String "sk-ant-api" -SimpleMatch
```
**Expect:** nothing printed. (`.env` is in `.gitignore`.)

**1e. Only LLM calls leave the machine (free)**
```powershell
python -m pytest -q tests/test_llm_network.py tests/test_llm_secrets.py
```
**Expect:** `6 passed`. These tests block every socket, check that LangSmith tracing is off, scan the source for other network calls, and look for a key in API responses and logs.

---

## Deliverable 2: add and update models; list providers and models with prices (free)

**2a. List them**
```powershell
python -m assistant llm models
```
**Expect:** each model with its provider, tier, and input and output price per million tokens. `*` marks the default.

**2b. Add and update a model (API)**

Start the server in **Window 1**:
```powershell
python -m assistant serve
```

In **Window 2**, run the setup from section 0 (`cd` and `activate`), then paste these two lines. Put the `ASSISTANT_API_TOKEN` value from your `.env` in place of `PASTE-TOKEN-FROM-.env`.
```powershell
$H = @{ Authorization = "Bearer PASTE-TOKEN-FROM-.env" }; $B = "http://127.0.0.1:8765/api/v2"
function Call($m, $p, $body) { try { $a = @{ Method=$m; Uri="$B$p"; Headers=$H; ContentType="application/json" }; if ($body) { $a.Body = ($body | ConvertTo-Json -Depth 5) }; $r = Invoke-RestMethod @a; ConvertTo-Json -InputObject $r -Depth 6 } catch { "HTTP $($_.Exception.Response.StatusCode.value__): $($_.ErrorDetails.Message)" } }
```

Then:
```powershell
Call POST "/llm/models" @{ id="claude-demo-model"; provider="anthropic"; tier=1; input_price="0.05"; output_price="0.25" }
Call PATCH "/llm/models/claude-demo-model" @{ input_price="0.06" }
Call GET "/llm/providers"
```
**Expect:**
- The new model, with its prices.
- The price changes to `0.06`.
- The providers list shows `"key_present": true`, and the key itself appears nowhere.

---

## Deliverable 3: a default model the user can change, checked first (free)

```powershell
python -m assistant llm default
python -m assistant llm default nope-model
python -m assistant llm default claude-fable-5-2
python -m assistant llm default claude-fable-5-2 --confirm
python -m assistant llm default claude-haiku-5-5
```
**Expect, line by line:**
1. The current default (`claude-haiku-5-5`).
2. **Stopped:** `cannot use nope-model: 'nope-model' is not in the catalog`.
3. **Warned:** `please confirm: claude-fable-5-2 is a stronger model … costs 2.0 times as much …`. Nothing changes.
4. With `--confirm` it changes, and the warnings are listed as confirmed.
5. Back to Haiku. This needs no confirmation, because Haiku is weaker and cheaper.

**Stopped when disabled.** Window 2 (server running):
```powershell
Call PATCH "/llm/models/claude-demo-model" @{ enabled=$false }
Call PUT "/llm/default-model" @{ model="claude-demo-model" }
```
**Expect:** `HTTP 422 … cannot use claude-demo-model: model 'claude-demo-model' is switched off`.

**The same check applies to any model in use**, for example one assistant's own model:
```powershell
Call PUT "/assistants/calendar/model" @{ model="claude-sonnet-5-5" }
Call PUT "/assistants/calendar/model" @{ model="claude-sonnet-5-5"; confirm=$true }
Call PUT "/assistants/calendar/model" @{ model=$null }
```
**Expect:**
1. `HTTP 409 please confirm: claude-sonnet-5-5 is a stronger model than claude-haiku-5-5 … costs 20.0 times as much …`
2. With `confirm` it is set: `"uses": "claude-sonnet-5-5"`.
3. `null` goes back to the default: `"uses": "claude-haiku-5-5"`.

---

## Deliverable 4: automatic retry and fallback, controlled by settings

**4a. Retry and fallback rules are settings, not code (free)**
```powershell
python -m assistant check | Select-String "llm_"
```
**Expect:** `llm_max_retries`, `llm_retry_wait_seconds`, `llm_timeout_seconds`, `llm_retry_on`, `llm_fallback_on` and `llm_fallback_order`, all marked **live**.

Change one in `config.toml` (add or edit lines such as these), save, and run the same command again:
```toml
llm_max_retries = 3
llm_fallback_order = ["claude-haiku-5-5", "claude-sonnet-5-5"]
```
**Expect:** the new values, with `from` = **config file**. A running server picks them up without a restart.

**4b. A real fallback with the real provider (live)**

Ask for a model the provider does not have. Anthropic answers "not found", and the gateway falls back. Window 2:
```powershell
Call PATCH "/llm/models/claude-demo-model" @{ enabled=$true }
Call POST "/assistants/general/chat" @{ message="Say hi in three words"; model="claude-demo-model" }
Call GET "/llm/requests?limit=1"
```
**Expect:**
- A real reply, with `"fallback_used": true`.
- In the request record: try 1 `claude-demo-model` **failed `model_not_found`**, then try 2 on the next model in `llm_fallback_order` succeeds. Each try is listed with its reason.

**4c. Timeouts, an odd reply, rate limits, credit running out (free, scripted)**

A real provider cannot be made to fail on demand, so the demo uses pretend providers. Only the providers are pretend; the gateway is the real code.
```powershell
python scripts/demo_m5.py
```
**Expect:**
- **Step 7:** try 1 `timeout`, try 2 `bad_response`, try 3 `rate_limit`, then try 4 on `fake-mid` succeeds. The waits are `[2.0, 4.0]` seconds (doubling, from `llm_retry_wait_seconds`).
- **Step 8:** the first provider is out of credit, so the other provider (`otherco`) answers.

---

## Deliverable 5: a clear, distinct error when every option is used up

**(free)** Use a secrets file with no key:
```powershell
"ASSISTANT_API_TOKEN=x" | Set-Content -Encoding ascii "$env:TEMP\nokey.env"
python -m assistant --env-file "$env:TEMP\nokey.env" chat general "hello"
```
**Expect:**
```
No model could answer after 3 tries on 3 model(s) (claude-haiku-5-5, claude-sonnet-5-5, ...); failures: no_key. The API key is missing: set ANTHROPIC_API_KEY in your .env file.
  try 1: ... skipped no_key
  ...
```
Over the API the same error is `503` with code `llm_unavailable` and a `tried` list. `python scripts/demo_m5.py`, **step 9** shows it for "no connection".

---

## Deliverable 6: every request recorded (input, output, tokens, cost), failed tries included; one way to see the total

```powershell
python -m assistant llm usage
python -m assistant llm usage --by assistant
python -m assistant llm usage --explain
```
**Expect:**
- **Total:** `total $…: N request(s) (F failed), T tr(ies) (… failed, … skipped); tokens … in / … out`. The failed `claude-demo-model` try and the no-key request from section 5 are counted.
- **`--by assistant`:** the cost per assistant.
- **`--explain`:** the costliest turns and **why**, for example "2 model calls in one turn", the size of the history, or "claude-haiku-5-5 would have cost about …".

The full record of one request (Window 2):
```powershell
Call GET "/llm/requests?limit=1"
```
**Expect:** `input` (the exact messages sent), `output`, the token counts, `cost_usd`, and every try with its own cost.

---

## Deliverable 7: the general, personal, calendar and task assistants; changes go through the services (live)

Each `chat` prints a conversation id. Keep it in a variable:
```powershell
python -m assistant chat personal "I prefer short answers. Please remember that."
$c = "PASTE-THE-CONVERSATION-ID"
python -m assistant chat general --conversation $c "What do you know about how I like answers?"
python -m assistant chat tasks --conversation $c "Add a task: send the invoice by Friday"
python -m assistant chat tasks --conversation $c "Mark the invoice task as done"
python -m assistant chat calendar --conversation $c "Create an event called Report review tomorrow at 10am for one hour"
python -m assistant history $c
```
**Expect:**
- Short replies (the preference is remembered).
- The task is created, then completed. The event is created.
- `history` shows under each reply: `done: created task …`, `done: completed …`, `done: created event …`, with the assistant, model and cost.

Check the data really changed through the services (Window 2):
```powershell
Call GET "/tasks"
Call GET "/events"
Call GET "/memories"
```

---

## Diego's scenario

| Situation | Command | Expect |
|---|---|---|
| "The report" matches 3 things | `python -m assistant chat calendar --conversation $c "Create two more events tomorrow: Report writing at 1pm and Report sync at 4pm"` then `python -m assistant chat calendar --conversation $c "Move the report to Wednesday 4pm"` | It **asks which one** and lists the 3. Nothing is moved. |
| Changes his mind | `… "Move Report review to 11am"` then `… "Actually, leave it where it was"` | Moved, then **undone**. `history` shows `done: undid: …`. |
| "Never schedule on Fridays" | `… "Remember: never schedule anything on Fridays"` then `… "Book a vendor call on Friday at 10am"` | **Refused** because of the rule, and asks whether to make an exception. The rule is kept word for word even when old turns get summarised. |
| No signal on a train | Stop the server, then `python -m assistant --env-file "$env:TEMP\nokey.env" history $c` | The whole conversation and its actions. This reads only the local database, with no model and no network. |
| After a restart | Close everything, open a new terminal, do section 0, then `python -m assistant chat general --conversation $c "What did we do today?"` | It continues the same conversation and remembers the preference and the Friday rule. |
| A teammate rewrites the wording | `mkdir data\prompts; Copy-Item src\assistant\assistants\prompts\general.md data\prompts\`, edit `data\prompts\general.md`, then `Call GET "/assistants"` | `general` shows a **new `prompt_version`** and `prompt_source` = your file. Rate replies with `Call POST "/messages/<message_id>/feedback" @{ rating="up" }`. `Call GET "/assistants/prompts"` then compares the versions: up and down votes and cost per turn. |
| "Where did the money go?" | `python -m assistant llm usage --by day`, then `python -m assistant llm usage --explain` | The cost per day, and the reasons simple questions cost more. |
| Slow, odd reply, rate limit, credit out | `python scripts/demo_m5.py` | Steps 7–9 (see deliverables 4 and 5). |

---

## Deliverable 8: automated tests with no live model (free)

```powershell
python -m pytest -q
python -m pytest -v -rs -s tests/seed/test_m5_seed.py
```

| What the brief says the tests must cover | Test file |
|---|---|
| Fallback and retry | `tests/test_llm_gateway.py` |
| The exhausted-fallback error | `tests/test_llm_gateway.py` |
| The checks and warnings when the default model changes | `tests/test_llm_catalog.py` |
| Cost calculation and the total | `tests/test_llm_cost.py` |
| Keys never in responses or logs | `tests/test_llm_secrets.py` |

`tests/conftest.py` points the key loader at an empty file, so no test can ever read your real `.env` or call a real model.

---

## "Before you code": the plan

- `docs/m5-plan.md`: the one-page plan (risks, assumptions, open questions, how you know you are done).
- `docs/m5-design.md`: the design.
- `docs/gap-log.md`: the gaps in the brief and how each was filled (G65–G82 are M5).
