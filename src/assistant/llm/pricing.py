"""What one model call cost, worked out from its token counts and the model's prices.

Prices are US dollars per MILLION tokens. Providers report:
  input_tokens  = every input token, INCLUDING those read from or written to the prompt cache
  cache_read    = input tokens read from the cache (much cheaper)
  cache_creation= input tokens written to the cache (a bit dearer than normal input)
so normal input = input_tokens - cache_read - cache_creation.
Some models charge more for every token when the prompt is long (long_context.above_tokens).
"""

from decimal import Decimal

MILLION = Decimal(1_000_000)


def prices_for(model: dict, input_tokens: int) -> dict:
    """The four prices that apply to a call with this many input tokens."""
    prices = {"input": model["input_price"], "output": model["output_price"],
              "cache_read": model["cache_read_price"], "cache_write": model["cache_write_price"]}
    long_context = model.get("long_context") or None
    if long_context and input_tokens > int(long_context.get("above_tokens", 0)):
        prices = {k: str(long_context.get(k, v)) for k, v in prices.items()}
        prices["long_context"] = True
    return prices


def usage_numbers(usage: dict | None) -> dict:
    """LangChain's usage_metadata -> our four token counts."""
    usage = usage or {}
    details = usage.get("input_token_details") or {}
    return {"input_tokens": int(usage.get("input_tokens") or 0),
            "output_tokens": int(usage.get("output_tokens") or 0),
            "cache_read_tokens": int(details.get("cache_read") or 0),
            "cache_write_tokens": int(details.get("cache_creation") or 0)}


def cost(prices: dict, tokens: dict) -> Decimal:
    """Exact cost in dollars (Decimal; never a float)."""
    cached = tokens["cache_read_tokens"] + tokens["cache_write_tokens"]
    plain_input = max(0, tokens["input_tokens"] - cached)
    total = (plain_input * Decimal(prices["input"])
             + tokens["cache_read_tokens"] * Decimal(prices["cache_read"])
             + tokens["cache_write_tokens"] * Decimal(prices["cache_write"])
             + tokens["output_tokens"] * Decimal(prices["output"]))
    return total / MILLION
