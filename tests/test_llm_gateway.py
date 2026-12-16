"""M5 gateway: retries, fallback, the exhausted error, and that every try is recorded. No live model."""

import threading
import time
from decimal import Decimal

import pytest
from langchain_core.messages import HumanMessage

from assistant.llm.errors import AllModelsFailed, RequestRejected, StoppedByUser
from assistant.llm.fake import Fail, Odd, ToolCall

ASK = [HumanMessage("What is on today?")]


def call(llm, **options):
    return llm.services.gateway.invoke(ASK, **options)


def tries(llm, request_id):
    return [(t["model"], t["status"], t["error_kind"]) for t in llm.services.store.llm.request(request_id)["tries"]]


def test_a_passing_failure_is_retried_on_the_same_model_with_growing_waits(llm):
    llm.script.add("fake-big", Fail("timeout"), Fail("overloaded"), "Two meetings.")
    result = call(llm)
    assert result.model == "fake-big" and result.message.content == "Two meetings."
    assert tries(llm, result.request_id) == [("fake-big", "failed", "timeout"), ("fake-big", "failed", "overloaded"),
                                             ("fake-big", "ok", None)]
    assert llm.sleeps == [2.0, 4.0]                       # llm_retry_wait_seconds, doubled
    record = llm.services.store.llm.request(result.request_id)
    assert [t["reason"] for t in record["tries"]] == ["the default model", "retry 1 after timeout",
                                                      "retry 2 after overloaded"]
    assert not result.fallback_used


def test_retry_after_from_the_provider_is_respected_but_never_beyond_the_maximum(llm):
    llm.script.add("fake-big", Fail("rate_limit", retry_after=7), "ok")
    call(llm)
    assert llm.sleeps == [7.0]                             # asked for 7 s; our own wait would be 2 s

    llm.sleeps.clear()
    llm.script.add("fake-big", Fail("rate_limit", retry_after=600))       # 10 minutes: too long to wait
    llm.script.add("fake-mid", "answer from the next model")
    result = call(llm)
    assert llm.sleeps == [] and result.model == "fake-mid"


def test_after_the_last_retry_the_next_model_is_tried_in_the_configured_order(llm):
    llm.script.add("fake-big", Fail("server_error"), Fail("server_error"), Fail("server_error"))
    llm.script.add("fake-mid", "from mid")
    result = call(llm)
    assert result.model == "fake-mid" and result.fallback_used
    assert tries(llm, result.request_id)[-1] == ("fake-mid", "ok", None)
    assert llm.services.store.llm.request(result.request_id)["tries"][-1]["reason"] == \
        "fallback after server_error on fake-big"

    llm.settings(llm_fallback_order=["fake-small", "fake-mid"])           # live: no restart
    llm.script.add("fake-big", Fail("model_not_found"))
    llm.script.add("fake-small", "from small")
    assert call(llm).model == "fake-small"


def test_retry_count_and_which_failures_fall_back_are_settings(llm):
    llm.settings(llm_max_retries=0)
    llm.script.add("fake-big", Fail("timeout"))
    llm.script.add("fake-mid", "mid")
    result = call(llm)
    assert tries(llm, result.request_id) == [("fake-big", "failed", "timeout"), ("fake-mid", "ok", None)]
    assert llm.sleeps == []

    llm.settings(llm_fallback_on=["credit"], llm_retry_on=[])           # a timeout now stops at once
    llm.script.add("fake-big", Fail("timeout"))
    with pytest.raises(RequestRejected) as caught:
        call(llm)
    assert not isinstance(caught.value, AllModelsFailed)
    assert [t["model"] for t in caught.value.tried] == ["fake-big"]


def test_a_provider_wide_failure_skips_that_providers_other_models(llm):
    """Diego's key has run out of credit: no point trying the same provider's other models."""
    llm.script.add("fake-big", Fail("credit", "Your credit balance is too low"))
    llm.script.add("fake-small", "from the other provider")
    result = call(llm)
    assert tries(llm, result.request_id) == [("fake-big", "failed", "credit"), ("fake-mid", "skipped", "credit"),
                                             ("fake-small", "ok", None)]
    assert llm.script.calls_to("fake-mid") == 0


def test_when_everything_is_used_up_a_distinct_error_says_what_was_tried(llm):
    llm.script.add("fake-big", Fail("timeout"), Fail("timeout"), Fail("timeout"))
    llm.script.add("fake-mid", Fail("rate_limit"), Fail("rate_limit"), Fail("rate_limit"))
    llm.script.add("fake-small", Fail("connection"), Fail("connection"), Fail("connection"))
    with pytest.raises(AllModelsFailed) as caught:
        call(llm)
    error = caught.value
    assert error.code == "llm_unavailable"
    assert len(error.tried) == 9
    assert [t["model"] for t in error.tried] == ["fake-big"] * 3 + ["fake-mid"] * 3 + ["fake-small"] * 3
    assert "9 tries on 3 model(s) (fake-big, fake-mid, fake-small)" in error.message
    assert "connection, rate_limit, timeout" in error.message
    record = llm.services.store.llm.request(error.request_id)
    assert record["status"] == "failed" and record["error_kind"] == "exhausted" and record["attempts"] == 9


def test_the_exhausted_error_over_the_api_is_503_with_every_try(llm):
    for model in ("fake-big", "fake-mid", "fake-small"):
        llm.script.add(model, *[Fail("overloaded")] * 3)
    response = llm.client.post("/api/v2/assistants/general/chat", json={"message": "hello"})
    assert response.status_code == 503
    body = response.json()["error"]
    assert body["code"] == "llm_unavailable"
    assert len(body["details"]["tried"]) == 9 and body["details"]["conversation_id"]
    assert {t["error_kind"] for t in body["details"]["tried"]} == {"overloaded"}


def test_a_missing_key_gives_a_clear_error_naming_the_variable(llm):
    """The real catalog (Anthropic) with no ANTHROPIC_API_KEY anywhere: skipped, and said why."""
    llm.services.store.llm.set_state("default_model", "claude-opus-5-5")
    llm.settings(llm_fallback_order=["claude-sonnet-5-5", "claude-haiku-5-5"])
    with pytest.raises(AllModelsFailed) as caught:
        call(llm)
    assert {t["error_kind"] for t in caught.value.tried} == {"no_key"}
    assert "ANTHROPIC_API_KEY" in caught.value.message and ".env" in caught.value.message


def test_an_odd_answer_is_retried_and_its_cost_still_counted(llm):
    """The provider returns something odd: it is not shown, it is retried - and it was paid for."""
    llm.script.add("fake-big", Odd(), "A proper answer.")
    result = call(llm)
    record = llm.services.store.llm.request(result.request_id)
    odd, good = record["tries"]
    assert (odd["status"], odd["error_kind"]) == ("failed", "bad_response")
    assert float(odd["cost_usd"]) > 0
    assert Decimal(record["cost_usd"]) == Decimal(odd["cost_usd"]) + Decimal(good["cost_usd"])


def test_a_tool_call_for_a_tool_that_does_not_exist_is_a_bad_response(llm):
    llm.script.add("fake-big", ToolCall("delete_everything", {}), "fine")
    result = call(llm, tools=[{"name": "find_events", "description": "x", "parameters": {"type": "object"}}])
    assert tries(llm, result.request_id)[0] == ("fake-big", "failed", "bad_response")


def test_a_refusal_falls_back_without_retrying(llm):
    llm.settings(llm_retry_on=["timeout"])
    llm.script.add("fake-big", Fail("refusal"))
    llm.script.add("fake-mid", "answered")
    assert call(llm).model == "fake-mid"


def test_an_invalid_request_stops_at_once(llm):
    llm.script.add("fake-big", Fail("bad_request", "messages: roles must alternate"))
    with pytest.raises(RequestRejected) as caught:
        call(llm)
    assert "Trying again would not help" in caught.value.message
    assert llm.script.calls_to("fake-mid") == 0


def test_a_disabled_model_is_skipped_and_said_so(llm):
    llm.services.store.llm.update_model("fake-mid", {"enabled": False})
    llm.script.add("fake-big", *[Fail("timeout")] * 3)
    llm.script.add("fake-small", "small")
    result = call(llm)
    assert tries(llm, result.request_id)[3] == ("fake-mid", "skipped", "disabled")


def test_streaming_sends_pieces_and_a_failure_before_the_first_piece_still_falls_back(llm):
    pieces = []
    llm.script.add("fake-big", Fail("timeout"), Fail("timeout"), Fail("timeout"))
    llm.script.add("fake-mid", "one two three")
    result = call(llm, on_chunk=pieces.append)
    assert "".join(pieces) == "one two three" and result.model == "fake-mid"


def test_a_stream_that_breaks_after_text_was_shown_is_not_silently_restarted(llm, monkeypatch):
    from assistant.llm import fake

    def broken_stream(self, messages, stop=None, run_manager=None, **kwargs):
        from langchain_core.messages import AIMessageChunk
        from langchain_core.outputs import ChatGenerationChunk
        yield ChatGenerationChunk(message=AIMessageChunk(content="Half an "))
        raise Fail("connection")

    monkeypatch.setattr(fake.ScriptedChatModel, "_stream", broken_stream)
    with pytest.raises(RequestRejected) as caught:
        call(llm, on_chunk=lambda text: None)
    assert "broke off" in caught.value.message
    assert llm.script.calls_to("fake-mid") == 0


def test_stopping_a_request(llm):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(StoppedByUser):
        call(llm, cancel=cancel)


def test_no_more_model_calls_at_once_than_the_limit(llm):
    llm.settings(llm_max_concurrent=2)
    busy, most = [0], [0]
    lock = threading.Lock()

    def slow(messages):
        with lock:
            busy[0] += 1
            most[0] = max(most[0], busy[0])
        time.sleep(0.05)
        with lock:
            busy[0] -= 1
        return "done"

    llm.script.default = slow
    threads = [threading.Thread(target=call, args=(llm,)) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert most[0] == 2
    assert len(llm.services.store.llm.list_requests(status="ok")) == 6
