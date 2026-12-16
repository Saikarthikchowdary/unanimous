# M5 Design note: LLM gateway and first agents

## What was built and why
| Part | File | Why this way |
|---|---|---|
| Gateway | `llm/gateway.py` | One place that calls models, so retries, fallback, limits, recording and cost cannot be skipped by anyone. |
| Chat model for LangChain | `llm/chat_model.py` | LangChain/LangGraph agents accept any chat model. Giving them `GatewayChatModel` routes every agent step through the gateway without changing the agents. |
| Providers | `llm/providers.py` | Anthropic built in; any LangChain provider via `init_chat_model` (install its package, add a provider row, put its key in `.env`); scripted "fake" providers for tests. The provider's own retries are off (`max_retries=0`), so every try is ours: counted, recorded and following the settings. |
| Catalog and checks | `llm/catalog.py` | Prices and tiers live in the database so they can change without a release. Each check gives a reason. |
| Error kinds | `llm/errors.py` | Retry and fallback decisions use a small set of words the user can put in settings, not exception classes. |
| Cost | `llm/pricing.py`, `storage/llm.py` | Exact `Decimal` arithmetic; prices kept with each try, so a later price change never rewrites history. |
| Assistants | `assistants/` | `create_agent` graphs with tools that call the M3 services; history kept in our own database. |

## One request through the gateway
```
invoke(messages, tools, model?)            (model? = asked for / assistant's / default, with the reason)
  wait for a free slot (llm_max_concurrent)
  chain = [first model] + llm_fallback_order
  for each model in chain:
      skipped? (unknown, disabled, provider off, package missing, no key, provider already failed)
          -> record a "skipped" try, go on
      for try 1 .. 1 + llm_max_retries:
          call the model (timeout = llm_timeout_seconds)
          check the answer (empty, broken or unknown tool call, refusal = failure)
          ok        -> record try (tokens, cost, prices), close request, return
          failure   -> record try (an odd answer's tokens are still charged)
                       kind in llm_retry_on and tries left -> wait (2 s, 4 s, 8 s... at most
                           llm_retry_max_wait_seconds; a longer Retry-After means move on) and retry
                       kind not in llm_fallback_on          -> stop: RequestRejected (502)
                       kind credit/auth/no_key              -> skip this provider's other models
                       otherwise                            -> next model
  nothing left -> AllModelsFailed (503 llm_unavailable) with every try
```

| Kind | Typical cause | Default |
|---|---|---|
| timeout, rate_limit, overloaded, server_error, connection, bad_response | provider slow, busy, or an odd answer | retry, then fall back |
| credit, auth, no_key | key out of credit, refused, missing | fall back, skipping the provider |
| model_not_found, refusal, unknown | model gone, model declined | fall back |
| bad_request | our request is invalid | stop (another model would refuse it too) |
| stream_cut | a streamed answer broke after text was shown | stop, with "the answer broke off" |

## Model checks
`check_switch(current, new)` is used by `PUT /llm/default-model`, `PUT /assistants/{name}/model` and a
`model` in a chat message:
* **errors** stop the change: `unknown`, `disabled`, `provider_disabled`, `not_installed`, `no_key`;
* **warnings** need `confirm=true` (409 `confirmation_required` otherwise): `stronger` (higher tier), and
  `more_expensive` when the input or output price is at least `llm_warn_price_ratio` (1.5) times the current one.
A model in use (the default or an assistant's) cannot be switched off.

## What is recorded
* `llm_requests`: purpose (chat/summary), assistant, conversation, **turn** (one user message), prompt
  version, requested model and **why**, final model, input messages and tool names (masked), output,
  totals, error, and an `explanation` of the input (system prompt and history size, messages shortened).
* `llm_attempts`: every try with its reason ("retry 1 after timeout", "fallback after credit on X"),
  status (ok / failed / skipped), error kind and text (masked), tokens including cache, cost and prices.
* M1 run records: `llm.attempt` and `llm.request` with `cost_usd`, so `assistant runs` totals cost per run.
* Totals: `GET /llm/usage?group_by=model|provider|assistant|purpose|day|prompt_version|status`.
  `GET /llm/usage/explain` lists the costliest turns with reasons: several model calls, failed tries
  that cost money, much input for little output, a summary made, a strong model where the cheapest
  usable one would have cost $x.

## Assistants
| Name | Tools | Changes data? |
|---|---|---|
| general | remember, forget, list_memories | only memories |
| personal | the above + find_events, find_tasks (read only) | only memories |
| calendar | memory tools + find/create/move/cancel events + undo_last_change | yes, via CalendarService |
| tasks | memory tools + find/create/update/complete/reopen/delete tasks + undo_last_change | yes, via TaskService |

Every change uses the M3 service with `actor = "assistant:<name>"` and the version just read, so the M2 merge
rule, history, trash and hooks all apply. Guarantees enforced in code, not left to the model:
* **AMBIGUOUS:** words matching several records change nothing; the model gets the list and is told to ask.
* **BLOCKED:** a new or moved event on a day a scheduling rule keeps free is refused unless `override_rule=true`.
* **REPEATS:** moving or cancelling a repeating event needs one occurrence or `whole_series=true`.
* **Undo:** each change is written into the reply's `data.actions`; `undo_last_change` reverses the newest one
  (and a second undo redoes it), also in a later turn or after a restart.

## One turn
1. Check a requested model; mask anything key-like in the message.
2. Save the user message (a re-send of an unanswered message is not saved twice).
3. Shorten: newest **whole** turns within `llm_context_tokens`; older turns go into a stored summary made by
   `llm_summary_model`, extended only when more turns drop out; the user's own sentences with "never / always /
   prefer / remember / from now on..." from the dropped part are kept word for word.
4. System prompt = prompt file + preferences + `style:<assistant>` + scheduling rules + facts + summary + kept
   sentences + the date and time in the user's zone.
5. `create_agent(GatewayChatModel, tools).invoke(...)`, at most 12 model calls per turn.
6. Save the reply with `data`: assistant, model(s), fallback used, request ids, cost, actions, prompt version.

Streaming: `POST /assistants/{name}/chat/stream` (SSE: `chunk`... `done` with the saved reply, or `error`) and
the WebSocket source `chat`. Closing the stream sets a stop flag the gateway checks between pieces. Retries and
fallback happen only before the first piece is shown; after that a break ends the answer and says so.

## Prompts and "better or worse?"
Prompts are files (`assistants/prompts/*.md`); a file in `<data_dir>/prompts/` replaces one without a release.
The version is the first 12 hex characters of the text's SHA-256. Every request and reply records it.
`GET /assistants/prompts?include_text=true` shows each version's text, replies, thumbs up/down with comments,
failed requests, model calls and cost per turn, so two wordings can be compared on the same numbers.

## Keys and the network
* Keys: environment or `.env` only, read at call time, every value registered with `redact`; providers store
  the variable **name**; answers show `key_present`; anything key-like in chat text, tool arguments, errors,
  records and replies is masked.
* Network: LangSmith/LangChain tracing is forced off when `assistant.llm` is imported. The only code that
  makes a network client is `ProviderRegistry.build` (`tests/test_llm_network.py` checks the source and
  blocks sockets during a whole conversation).

## Deviations / limits
* Token counts for shortening are estimated (4 characters ≈ 1 token); actual counts come from the provider.
* A stream that breaks after text was shown is not retried (the user already saw part of it); its tokens are
  unknown and recorded as 0.
* One key is available (Anthropic), so provider fallback is proven with scripted providers (G6, G75).
