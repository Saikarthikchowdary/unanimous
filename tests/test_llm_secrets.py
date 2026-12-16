"""M5: API keys never appear in any answer, log, run record or the database."""

import json
import logging

from assistant.llm import keys
from assistant.llm.fake import Fail, ToolCall
from assistant.llm.providers import ProviderRegistry
from assistant.logging_setup import setup_logging
from assistant.settings import Settings

# Deliberately NOT shaped like any known key pattern: only the "known secret" protection can catch it.
PLAIN_KEY = "zq7UNUSUALsecret998877value"
ANTHROPIC_SHAPED = "sk-ant-FAKE-test-key-0000-abcdef"


def everything_the_api_shows(llm, conversation_id: str) -> str:
    paths = ["/api/v2/llm/providers", "/api/v2/llm/models", "/api/v2/llm/default-model", "/api/v2/llm/settings",
             "/api/v2/llm/usage", "/api/v2/llm/usage/explain", "/api/v2/llm/requests?limit=500",
             "/api/v2/assistants", "/api/v2/assistants/prompts?include_text=true",
             f"/api/v2/conversations/{conversation_id}", "/openapi.json", "/api/v2/activity"]
    shown = [llm.client.get(path).text for path in paths]
    for request in llm.client.get("/api/v2/llm/requests?limit=500").json():
        shown.append(llm.client.get(f"/api/v2/llm/requests/{request['id']}").text)
    return "\n".join(shown)


def test_keys_never_appear_in_responses_logs_runs_or_the_database(llm, monkeypatch, tmp_path, isolated_run,
                                                                   caplog):
    monkeypatch.setenv("FAKECO_API_KEY", PLAIN_KEY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_SHAPED)
    setup_logging(Settings(data_dir=tmp_path / "data"), console=False)
    llm.services.store.llm.update_provider("fakeco", {"key_env": "FAKECO_API_KEY"})
    caplog.set_level(logging.DEBUG)

    # The provider fails with an error message that repeats the key (some providers do this),
    # and a user pastes a key into the chat.
    llm.script.add("fake-big", *[Fail("auth", f"invalid x-api-key: {PLAIN_KEY}")] * 2)   # both model calls
    llm.script.add("fake-small", ToolCall("remember", {"text": f"my key is {ANTHROPIC_SHAPED}"}), "Noted.")
    answer = llm.client.post("/api/v2/assistants/personal/chat",
                             json={"message": f"keep this safe: {PLAIN_KEY} and {ANTHROPIC_SHAPED}"})
    assert answer.status_code == 200
    for model in ("fake-big", "fake-mid", "fake-small"):
        llm.script.add(model, *[Fail("server_error", f"upstream said {PLAIN_KEY}")] * 3)
    failed = llm.client.post("/api/v2/assistants/general/chat", json={"message": "hello again"})
    assert failed.status_code == 503

    providers = llm.client.get("/api/v2/llm/providers").json()
    fakeco = next(p for p in providers if p["name"] == "fakeco")
    assert fakeco["key_env"] == "FAKECO_API_KEY" and fakeco["key_present"] is True   # says only: it is set
    anthropic = next(p for p in providers if p["name"] == "anthropic")
    assert anthropic["key_present"] is True and anthropic["available"] is True

    conversation_id = answer.json()["conversation_id"]
    places = {
        "API answers": everything_the_api_shows(llm, conversation_id) + answer.text + failed.text,
        "log records": caplog.text,
        "log file": "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "data" / "logs").glob("*")),
        "run record": isolated_run.events_file.read_text(encoding="utf-8"),
    }
    db_dir = llm.services.store.db.path.parent
    places["database"] = "".join(p.read_bytes().decode("latin-1") for p in db_dir.glob("assistant.db*"))
    for where, text in places.items():
        at = text.find(PLAIN_KEY)
        assert at < 0, f"key found in {where}: ...{text[max(0, at - 150):at + 40]}"
        assert ANTHROPIC_SHAPED not in text, f"key found in {where}"
    assert "***" in places["API answers"]                               # masked, not dropped silently


def test_a_real_provider_model_object_does_not_show_its_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", PLAIN_KEY)
    registry = ProviderRegistry()
    provider = {"name": "anthropic", "kind": "anthropic", "package": "langchain_anthropic",
                "key_env": "ANTHROPIC_API_KEY", "enabled": True}
    model = {"id": "claude-haiku-5-5"}
    chat = registry.build(provider, model, Settings())                 # built only: nothing is sent
    assert chat.max_retries == 0                                        # the gateway does all retrying
    assert PLAIN_KEY not in repr(chat) and PLAIN_KEY not in str(chat)
    assert PLAIN_KEY not in json.dumps(chat.model_dump(), default=str)


def test_keys_are_read_from_the_env_file_and_registered_for_masking(tmp_path, monkeypatch):
    from assistant.redact import redact_text

    env = tmp_path / ".env"
    env.write_text("OTHER_KEY=fromthefile123456\n", encoding="utf-8")
    monkeypatch.setattr(keys, "_env_file", env)
    assert keys.get_key("OTHER_KEY") == "fromthefile123456"
    assert redact_text("echo fromthefile123456") == "echo ***"
    assert keys.get_key("MISSING_KEY") is None and keys.get_key(None) is None
