"""Month-end questions: where did the money go, and why did simple questions sometimes cost so much?

The totals come from LLMStore.usage (grouped by model, assistant, day...). This module explains the
costliest TURNS (one user message and everything the assistant did to answer it), in words:
  * several model calls in one turn (each tool round sends the whole conversation again);
  * failed tries that still cost money (an odd answer is paid for);
  * a lot of input for a short answer (long prompt, long history, many tools);
  * a strong model for a small job - and what the cheapest available model would have cost;
  * a summary made in that turn (the conversation had grown long).
"""

from collections import defaultdict
from decimal import Decimal

from assistant.llm import pricing
from assistant.storage.llm import money


def _cheapest(models: list[dict], usable) -> dict | None:
    usable = [m for m in models if m["enabled"] and (usable is None or usable(m["id"]))]
    return min(usable, key=lambda m: (Decimal(m["input_price"]) + Decimal(m["output_price"])), default=None)


def explain(store, since=None, until=None, limit: int = 10, usable=None) -> dict:
    """usable(model_id) -> bool: only suggest models the user can use now (catalog.problem)."""
    requests = store.llm.turns(since, until)
    models = {m["id"]: m for m in store.llm.models()}
    cheapest = _cheapest(list(models.values()), usable)
    turns: dict = defaultdict(list)
    for request in requests:
        turns[request["turn_id"] or request["id"]].append(request)

    rows = []
    for turn_id, items in turns.items():
        cost = sum((Decimal(r["cost_usd"]) for r in items), Decimal(0))
        tries = [t for r in items for t in r["tries"]]
        failed_cost = sum((Decimal(t["cost_usd"]) for t in tries if t["status"] == "failed"), Decimal(0))
        chat_calls = [r for r in items if r["purpose"] == "chat"]
        input_tokens = sum(r["input_tokens"] for r in items)
        output_tokens = sum(r["output_tokens"] for r in items)
        reasons = []
        if len(chat_calls) > 1:
            reasons.append(f"{len(chat_calls)} model calls in one turn: each tool round sends the whole "
                           "conversation again")
        if failed_cost > 0:
            reasons.append(f"failed tries still cost ${money(failed_cost)} (answers that could not be used)")
        retries = sum(1 for t in tries if t["status"] == "failed")
        if retries and failed_cost == 0:
            reasons.append(f"{retries} failed tr{'y' if retries == 1 else 'ies'} (no cost, but slower)")
        if output_tokens and input_tokens > 20 * output_tokens:
            first = (chat_calls or items)[0].get("explanation") or {}
            parts = [text.format(first[key]) for key, text in (("system_prompt_tokens", "instructions ~{} tokens"),
                                                              ("history_tokens", "history ~{} tokens"),
                                                              ("tools", "{} tool descriptions"))
                     if first.get(key)]
            reasons.append(f"{input_tokens} tokens went in for {output_tokens} out"
                           + (f" ({', '.join(parts)})" if parts else ""))
        if any(r["purpose"] == "summary" for r in items):
            reasons.append("the conversation had grown long, so a summary of the older part was made")
        answered = [r["final_model"] for r in items if r["final_model"]]
        if cheapest and answered and any(m != cheapest["id"] for m in answered):
            tokens = {"input_tokens": input_tokens, "output_tokens": output_tokens,
                      "cache_read_tokens": sum(r["cache_read_tokens"] for r in items),
                      "cache_write_tokens": sum(r["cache_write_tokens"] for r in items)}
            alternative = pricing.cost(pricing.prices_for(cheapest, input_tokens), tokens)
            if alternative < cost:
                reasons.append(f"answered by {', '.join(dict.fromkeys(answered))} "
                               f"({'; '.join(dict.fromkeys(r['model_reason'] for r in items if r['model_reason']))}); "
                               f"{cheapest['id']} would have cost about ${money(alternative)}")
        rows.append({"turn_id": turn_id, "started_at": items[0]["started_at"], "assistant": items[0]["assistant"],
                     "conversation_id": items[0]["conversation_id"], "cost_usd": money(cost),
                     "model_calls": len(items), "input_tokens": input_tokens, "output_tokens": output_tokens,
                     "request_ids": [r["id"] for r in items], "why": reasons})

    rows.sort(key=lambda r: Decimal(r["cost_usd"]), reverse=True)
    total = sum((Decimal(r["cost_usd"]) for r in rows), Decimal(0))
    return {"total_cost_usd": money(total), "turns": len(rows),
            "average_turn_cost_usd": money(total / len(rows)) if rows else "0", "costliest": rows[:limit]}
