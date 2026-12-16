# M5 plan: LLM gateway and first agents

**Builds on:** M1 (settings, observability with `cost_usd`, secret masking), M2 (conversation storage, history
and undo), M3 (the services the assistants act through, hooks), M4 (work limiter, answer streams, the feed).

## What I will build
| Brief item | How |
|---|---|
| One gateway for every model call (LangChain + LangGraph) | `assistant/llm/gateway.py`. Assistants are LangChain `create_agent` graphs (LangGraph) whose chat model is `GatewayChatModel`, so every step, including each tool round, is a gateway request. No other code calls a provider. |
| Keys only from `.env` / environment, never stored, logged or returned | `llm/keys.py` reads at call time and registers each value for masking; the catalog stores only the variable's **name**; the API shows only `key_present`. |
| Add/update models; list providers and models with prices | `llm_providers` and `llm_models` tables (migration 0005), prices in exact decimals, seeded with Claude's current models. `GET/POST/PATCH /llm/providers`, `/llm/models`. |
| Default model, changeable, checked first | `PUT /llm/default-model`: **stop** if the model is unknown, disabled, its provider is disabled or not installed, or its key is missing; **warn** (409 `confirmation_required`, then `confirm=true`) if it is a higher tier or ≥ `llm_warn_price_ratio` times dearer. The same checks apply to a per-assistant model and to a model asked for in one message. |
| Fallback on failure or timeout; behaviour in settings | Live settings: `llm_max_retries`, `llm_retry_wait_seconds` (doubling) and `llm_retry_max_wait_seconds`, `llm_timeout_seconds`, `llm_retry_on`, `llm_fallback_on`, `llm_fallback_order`. Errors are classified into kinds; a provider-wide failure (credit, auth, no key) skips that provider's other models. |
| Clear error when everything is used up | `AllModelsFailed` → HTTP 503 `llm_unavailable`, listing every try (model, reason, error kind) and a hint (missing key, no credit, offline, rate limit). |
| Record of every request, input/output, tokens, cost, failed tries | `llm_requests` + `llm_attempts` (one row per try, including failed and skipped ones, with the prices used). Totals: `GET /llm/usage`, `assistant llm usage`, and `cost_usd` in the M1 run records. |
| General, personal, calendar and task assistants; changes go through the services | `assistants/`: tools call `CalendarService`, `TaskService` and a new `MemoryService` with actor `assistant:<name>`. |
| Tests without a live model | Scripted chat models (`llm/fake.py`). A socket guard proves nothing leaves the machine. |
| Stretch | Per-assistant style memories (`style:<assistant>`); "which model and why" on every request and try. |

## Seed items used (Seed Data Guide, M5 row)
| Seed item | Situation | Expected behaviour (decided before testing) |
|---|---|---|
| `conversations/` (all) | resume after a restart | every conversation continues from the database; what is sent stays within `llm_context_tokens` |
| `c14-week-planning-long-session` | long chat, early commitments | older turns summarised once (by a small model) and extended later; the user's own "never/always/prefer/remember" sentences kept word for word |
| `c09-morning-greeting` | short chat | sent whole; no summary |
| `feedback-samples.json` | rated replies | read as 20 thumbs up/down with reasons; the same shape as `POST /messages/{id}/feedback` |

## Risks
* **A key leaking** into a log, a record or an answer → keys are read only at call time and masked everywhere; a test scans every answer, log, run record and the database file.
* **Hidden network traffic** (LangChain can send traces to LangSmith) → tracing forced off on import; a test fails on any connection.
* **Runaway cost** (tool loops, retries on a dear model) → retries are capped, at most 12 model calls per turn, every try is priced, and `/llm/usage/explain` names the costly turns and why.
* **The model "forgetting" a rule** in a long chat → scheduling rules are enforced by the calendar tools in code; the user's own key sentences are never dropped by shortening.
* **The model guessing which "report"** → tools refuse to act on more than one match (`AMBIGUOUS`).
* **Double charging on retry of a request** → `Idempotency-Key` on chat; a re-sent unanswered message is not saved twice.

## Assumptions / could not tell from the brief
See gap log G65–G82: what "notably stronger or more expensive" means, which failures retry or fall back, what
happens to a stream that breaks halfway, where conversation memory lives, how prompts are versioned, how long
history may be, what a second provider is when only one key is available.

## Done when
* Every row above has a passing test; the five test areas the brief names are each covered by name.
* The seed tests pass on the seed laptop; `scripts/demo_m5.py` plays Diego's story with scripted models.
* With a real key in `.env`, `assistant chat general "hello"` answers, and `assistant llm usage` shows the cost.
