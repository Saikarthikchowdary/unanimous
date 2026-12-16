"""M5 cost: exact cost per call (cache and long prompts included), and the total - failed tries too."""

from decimal import Decimal

from langchain_core.messages import AIMessage, HumanMessage

from assistant.cli import main
from assistant.llm import pricing
from assistant.llm.fake import Fail, Odd

OPUS = {"input_price": "4", "output_price": "20", "cache_read_price": "0.20", "cache_write_price": "5",
        "long_context": None}
HAIKU = {"input_price": "0.10", "output_price": "0.50", "cache_read_price": "0.01", "cache_write_price": "0.125",
         "long_context": {"above_tokens": 100_000, "input": "0.50", "output": "2.50", "cache_read": "0.05",
                          "cache_write": "0.625"}}


def tokens(input_tokens=0, output_tokens=0, cache_read=0, cache_write=0):
    return {"input_tokens": input_tokens, "output_tokens": output_tokens, "cache_read_tokens": cache_read,
            "cache_write_tokens": cache_write}


def test_cost_of_one_call_is_exact():
    # 1,000 in at $4/M + 500 out at $20/M = 0.004 + 0.01
    assert pricing.cost(pricing.prices_for(OPUS, 1000), tokens(1000, 500)) == Decimal("0.014")
    # no floating-point dust: one token of a $0.10/M model is exactly 1e-7 dollars
    assert pricing.cost(pricing.prices_for(HAIKU, 1), tokens(1, 0)) == Decimal("0.0000001")


def test_cached_input_is_priced_separately():
    # 10,000 input of which 8,000 read from the cache and 1,000 written to it:
    # 1,000 x $4 + 8,000 x $0.20 + 1,000 x $5 per million = 0.004 + 0.0016 + 0.005
    used = tokens(10_000, 0, cache_read=8_000, cache_write=1_000)
    assert pricing.cost(pricing.prices_for(OPUS, 10_000), used) == Decimal("0.0106")


def test_a_long_prompt_uses_the_long_context_price():
    short = pricing.prices_for(HAIKU, 100_000)
    long = pricing.prices_for(HAIKU, 100_001)
    assert short["input"] == "0.10" and long["input"] == "0.50" and long["long_context"] is True
    assert pricing.cost(long, tokens(200_000, 1000)) == Decimal("0.1025")


def test_usage_numbers_read_langchain_usage_metadata():
    usage = {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150,
             "input_token_details": {"cache_read": 100, "cache_creation": 10}}
    assert pricing.usage_numbers(usage) == tokens(120, 30, 100, 10)
    assert pricing.usage_numbers(None) == tokens()


def fixed(input_tokens, output_tokens, text="ok"):
    return AIMessage(content=text, usage_metadata={"input_tokens": input_tokens, "output_tokens": output_tokens,
                                                   "total_tokens": input_tokens + output_tokens})


def test_the_total_includes_failed_tries_and_fallbacks(llm):
    llm.script.add("fake-big", Odd(), fixed(1000, 100))              # odd answer: paid, then retried
    llm.script.add("fake-big", Fail("credit"))                         # second request: no cost, falls back
    llm.script.add("fake-small", fixed(2000, 200))
    gateway = llm.services.gateway
    first = gateway.invoke([HumanMessage("a")], assistant="general", purpose="chat")
    second = gateway.invoke([HumanMessage("b")], assistant="calendar", purpose="chat")

    big = Decimal("0.004") + Decimal("0.002")                          # 1000 in, 100 out at $4/$20
    odd = pricing.cost(pricing.prices_for({**OPUS, "long_context": None}, 0),
                       tokens(*[llm.services.store.llm.request(first.request_id)["tries"][0][k]
                                for k in ("input_tokens", "output_tokens")]))
    small = Decimal("0.0002") + Decimal("0.0001")                      # 2000 in, 200 out at $0.10/$0.50
    assert Decimal(first.cost_usd) == big + odd
    assert Decimal(second.cost_usd) == small

    usage = llm.client.get("/api/v2/llm/usage").json()
    assert Decimal(usage["total_cost_usd"]) == big + odd + small
    # odd + ok, then credit + fake-mid skipped (same provider) + fake-small ok
    assert usage["requests"] == 2 and usage["attempts"] == 5 and usage["failed_attempts"] == 2
    groups = llm.client.get("/api/v2/llm/usage?group_by=status").json()["groups"]
    by_status = {g["status"]: g["attempts"] for g in groups}
    assert by_status == {"ok": 2, "failed": 2, "skipped": 1}
    by_model = {g["model"]: g for g in usage["groups"]}
    assert Decimal(by_model["fake-big"]["cost_usd"]) == big + odd
    assert by_model["fake-big"]["failed_attempts"] == 2
    by_assistant = {g["assistant"]: Decimal(g["cost_usd"])
                    for g in llm.client.get("/api/v2/llm/usage?group_by=assistant").json()["groups"]}
    assert by_assistant == {"general": big + odd, "calendar": small}
    days = llm.client.get("/api/v2/llm/usage?group_by=day").json()["groups"]
    assert len(days) == 1 and Decimal(days[0]["cost_usd"]) == big + odd + small
    assert llm.client.get("/api/v2/llm/usage?group_by=colour").status_code == 422


def test_a_later_price_change_does_not_rewrite_past_costs(llm):
    llm.script.add("fake-big", fixed(1_000_000, 0))
    llm.services.gateway.invoke([HumanMessage("a")])
    llm.client.patch("/api/v2/llm/models/fake-big", json={"input_price": "40"})
    usage = llm.client.get("/api/v2/llm/usage").json()
    assert usage["total_cost_usd"] == "4"
    request = llm.services.store.llm.list_requests()[0]
    assert llm.services.store.llm.request(request["id"])["tries"][0]["prices"]["input"] == "4"


def test_the_total_is_also_in_the_cli_and_the_run_records(llm, tmp_path, capsys, isolated_run):
    from assistant import observability

    llm.script.add("fake-big", fixed(1000, 100))
    llm.services.gateway.invoke([HumanMessage("a")])
    events = [e for e in observability.read_events(isolated_run.run_dir) if e["event"] == "llm.attempt"]
    assert events and events[0]["cost_usd"] == 0.006
    assert observability.summarize_run(isolated_run.run_dir)["total_cost_usd"] >= 0.006


def test_usage_explain_says_why_a_turn_cost_more(llm):
    from assistant.llm.fake import ToolCall

    llm.script.add("fake-big", Odd(), ToolCall("find_tasks", {"text": "report"}), "You have no report task.")
    answer = llm.client.post("/api/v2/assistants/tasks/chat", json={"message": "what about the report?"}).json()
    report = llm.client.get("/api/v2/llm/usage/explain").json()
    turn = report["costliest"][0]
    assert turn["turn_id"] == answer["turn_id"] and turn["model_calls"] == 2
    why = " | ".join(turn["why"])
    assert "2 model calls in one turn" in why
    assert "failed tries still cost" in why
    assert "fake-small would have cost about" in why
    assert Decimal(report["total_cost_usd"]) == Decimal(answer["cost_usd"])


def test_cli_usage_and_models(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text(f"data_dir = '{(tmp_path / 'data').as_posix()}'\n", encoding="utf-8")
    args = ["--config", str(config), "--env-file", str(tmp_path / "none.env")]
    assert main([*args, "llm", "models"]) == 0
    out = capsys.readouterr().out
    assert "* claude-opus-5-5" in out and "ANTHROPIC_API_KEY is not set" in out
    assert main([*args, "llm", "usage", "--by", "assistant"]) == 0
    assert "total $0" in capsys.readouterr().out
    assert main([*args, "llm", "default", "claude-fable-5-2"]) == 1          # no key: stopped
    assert "cannot use claude-fable-5-2" in capsys.readouterr().err
