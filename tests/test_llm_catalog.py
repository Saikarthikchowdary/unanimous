"""M5 catalog: providers and models with prices, the default model, and the checks before switching."""

import pytest

from assistant.services.errors import ConfirmationRequired, InUse, InvalidInput, ModelUnavailable


def test_the_catalog_starts_with_anthropics_models_and_prices(api):
    providers = api.client.get("/api/v2/llm/providers").json()
    anthropic = next(p for p in providers if p["name"] == "anthropic")
    assert anthropic["key_env"] == "ANTHROPIC_API_KEY" and anthropic["key_present"] is False
    assert anthropic["problem"] == "ANTHROPIC_API_KEY is not set: add it to your .env file"
    models = {m["id"]: m for m in anthropic["models"]}
    assert set(models) == {"claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"}
    assert (models["claude-opus-5-5"]["input_price"], models["claude-opus-5-5"]["output_price"]) == ("4", "20")
    assert models["claude-haiku-5-5"]["long_context"]["above_tokens"] == 100_000
    assert api.client.get("/api/v2/llm/default-model").json()["model"] == "claude-opus-5-5"


def test_models_can_be_added_and_their_price_changed(llm):
    created = llm.client.post("/api/v2/llm/models", json={
        "id": "fake-tiny", "provider": "otherco", "tier": 1, "input_price": "0.05", "output_price": 0.25})
    assert created.status_code == 201
    assert created.json()["output_price"] == "0.25" and created.json()["available"] is True
    changed = llm.client.patch("/api/v2/llm/models/fake-tiny", json={"input_price": "0.06",
                                                                     "price_checked_on": "2026-12-01"})
    assert changed.json()["input_price"] == "0.06"
    assert llm.client.post("/api/v2/llm/models", json={"id": "fake-tiny", "provider": "otherco", "tier": 1,
                                                       "input_price": 1, "output_price": 1}).status_code == 422
    for bad in ({"input_price": "-1"}, {"tier": 9}, {"input_price": "cheap"}):
        assert llm.client.patch("/api/v2/llm/models/fake-tiny", json=bad).status_code == 422


def test_a_provider_stores_only_the_name_of_its_key_variable(llm):
    """Pasting the key itself where the variable's name goes is refused: it would end up in the database."""
    refused = llm.client.post("/api/v2/llm/providers", json={"name": "openai", "package": "langchain_openai",
                                                             "key_env": "sk-proj-abc123def456ghi789"})
    assert refused.status_code == 422
    added = llm.client.post("/api/v2/llm/providers", json={"name": "mistralai", "package": "langchain_mistralai",
                                                           "key_env": "MISTRAL_API_KEY"}).json()
    assert added["available"] is False                      # langchain-mistralai is not installed here
    assert "not installed" in added["problem"]


def test_switching_to_an_unavailable_model_is_stopped(llm):
    catalog = llm.services.catalog
    llm.services.store.llm.update_model("fake-mid", {"enabled": False})
    for model, kind in (("no-such-model", "unknown"), ("fake-mid", "disabled"), ("claude-opus-5-5", "no_key")):
        check = catalog.check_switch("fake-big", model)
        assert not check["ok"] and check["errors"][0]["kind"] == kind
        with pytest.raises(ModelUnavailable):
            catalog.set_default(model, confirm=True)             # confirming does not get past a stop
    llm.services.store.llm.update_provider("otherco", {"enabled": False})
    assert catalog.check_switch("fake-big", "fake-small")["errors"][0]["kind"] == "provider_disabled"
    assert catalog.default_model() == "fake-big"                  # nothing changed


def test_a_stronger_or_dearer_model_needs_confirming(llm):
    llm.services.store.llm.set_state("default_model", "fake-small")
    response = llm.client.put("/api/v2/llm/default-model", json={"model": "fake-big"})
    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "confirmation_required"
    kinds = [w["kind"] for w in error["details"]["check"]["warnings"]]
    assert kinds == ["stronger", "more_expensive", "more_expensive"]
    assert "40.0 times as much per input token" in error["message"]
    assert llm.client.get("/api/v2/llm/default-model").json()["model"] == "fake-small"

    confirmed = llm.client.put("/api/v2/llm/default-model", json={"model": "fake-big", "confirm": True})
    assert confirmed.status_code == 200
    assert confirmed.json()["previous"] == "fake-small" and len(confirmed.json()["warnings"]) == 3
    assert llm.client.get("/api/v2/llm/default-model").json()["model"] == "fake-big"


def test_a_cheaper_or_weaker_model_needs_no_confirmation(llm):
    response = llm.client.put("/api/v2/llm/default-model", json={"model": "fake-small"})
    assert response.status_code == 200 and response.json()["warnings"] == []


def test_the_warning_threshold_is_a_setting(llm):
    catalog = llm.services.catalog
    llm.services.store.llm.update_model("fake-mid", {"tier": 4})               # same tier as big
    assert [w["kind"] for w in catalog.check_switch("fake-mid", "fake-big")["warnings"]] == \
        ["more_expensive", "more_expensive"]                                   # 2x the price, limit 1.5
    llm.settings(llm_warn_price_ratio=3.0)
    assert catalog.check_switch("fake-mid", "fake-big")["warnings"] == []


def test_an_assistant_can_have_its_own_model_with_the_same_checks(llm):
    assert llm.client.put("/api/v2/assistants/calendar/model", json={"model": "fake-small"}).status_code == 200
    assert llm.services.catalog.model_for("calendar") == ("fake-small", "chosen for the calendar assistant")
    assert llm.client.put("/api/v2/assistants/calendar/model", json={"model": "fake-big"}).status_code == 409
    assert llm.client.put("/api/v2/assistants/calendar/model", json={"model": "nope"}).status_code == 422
    assert llm.client.put("/api/v2/assistants/calendar/model", json={"model": None}).json()["uses"] == "fake-big"
    assert llm.client.put("/api/v2/assistants/nobody/model", json={"model": None}).status_code == 404


def test_a_model_in_use_cannot_be_switched_off(llm):
    with pytest.raises(InUse):
        llm.services.catalog.update_model("fake-big", {"enabled": False})
    assert llm.client.patch("/api/v2/llm/models/fake-big", json={"enabled": False}).json()["error"]["code"] == "in_use"
    llm.services.catalog.update_model("fake-mid", {"enabled": False})        # not in use: fine


def test_a_model_asked_for_in_one_message_is_checked_too(llm):
    llm.services.store.llm.set_state("default_model", "fake-small")
    refused = llm.client.post("/api/v2/assistants/general/chat", json={"message": "hi", "model": "fake-big"})
    assert refused.status_code == 409
    llm.script.add("fake-big", "Hello!")
    answer = llm.client.post("/api/v2/assistants/general/chat",
                             json={"message": "hi", "model": "fake-big", "confirm_model": True}).json()
    assert answer["model"] == "fake-big" and len(answer["warnings"]) == 3
    request = llm.client.get(f"/api/v2/llm/requests/{answer['request_ids'][0]}").json()
    assert request["model_reason"] == "asked for in this request"
    with pytest.raises(InvalidInput):
        llm.services.assistants.chat("general", "hi", model="missing-model")


def test_unknown_model_fields_are_refused(llm):
    assert llm.client.patch("/api/v2/llm/models/fake-big", json={"api_key": "x"}).status_code == 422
    with pytest.raises(InvalidInput):
        llm.services.catalog.update_model("fake-big", {"api_key": "x"})


def test_set_default_without_confirm_raises_confirmation_required(llm):
    llm.services.store.llm.set_state("default_model", "fake-mid")
    with pytest.raises(ConfirmationRequired):
        llm.services.catalog.set_default("fake-big")
