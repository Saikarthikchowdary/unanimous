"""UI M1: /status, /settings (read and change safe settings) and the CORS allow-list for the frontend."""

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from assistant.api import create_app
from assistant.settings import Settings, SettingsStore
from tests.conftest import API_TOKEN

FRONTEND = "http://127.0.0.1:5173"


@pytest.fixture
def system(make_api, tmp_path):
    """An app whose /settings works on its own config.toml and .env in a temp folder."""
    config = tmp_path / "config.toml"
    config.write_text('# my settings\nlog_level = "INFO"   # keep this comment\njob_workers = 2\n', encoding="utf-8")
    env = tmp_path / "test.env"
    env.write_text("ASSISTANT_TIMEZONE=Europe/Zurich\nANTHROPIC_API_KEY=sk-ant-test-secret-value\n", encoding="utf-8")
    store = SettingsStore(config, env, {"data_dir": str(tmp_path / "data")})
    api = make_api()
    app = create_app(api.services, store.get, API_TOKEN, settings_store=store)
    client = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {API_TOKEN}"})
    return client, store, config


def by_name(body):
    return {item["name"]: item for item in body["settings"]}


def test_settings_show_value_source_and_when_a_change_applies(system):
    client, _, _ = system
    response = client.get("/api/v2/settings")
    assert response.status_code == 200 and response.headers["ETag"]
    items = by_name(response.json())
    assert items["log_level"].items() >= {"value": "INFO", "source": "file", "applies": "now",
                                          "editable": True}.items()
    assert items["job_workers"]["kind"] == "integer" and items["job_workers"]["min"] == 1
    assert items["job_workers"]["max"] == 16
    assert items["port"]["applies"] == "restart" and items["port"]["source"] == "default"
    assert items["log_level"]["choices"] == ["DEBUG", "INFO", "WARNING", "ERROR"]
    assert items["llm_effort"]["nullable"] is True
    # set in .env: shown with its source, and the screen says where to change it
    assert items["timezone"]["source"] == ".env" and not items["timezone"]["editable"]
    assert ".env" in items["timezone"]["locked_reason"]
    # access settings are shown but locked
    assert not items["workspaces"]["editable"] and not items["cors_origins"]["editable"]
    assert response.json()["precedence"][0].startswith("Command line")


def test_secrets_are_never_returned_only_whether_they_are_set(system):
    client, _, _ = system
    response = client.get("/api/v2/settings")
    assert "sk-ant-test-secret-value" not in response.text
    items = by_name(response.json())
    assert items["anthropic_api_key"]["value"] is None and items["anthropic_api_key"]["present"] is True
    assert items["api_token"]["present"] is False and not items["api_token"]["editable"]


def test_a_live_change_is_written_to_the_file_and_applies_at_once(system):
    client, store, config = system
    tag = client.get("/api/v2/settings").headers["ETag"]
    response = client.patch("/api/v2/settings", json={"changes": {"log_level": "DEBUG", "port": 8800}},
                            headers={"If-Match": tag})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["applied_now"] == ["log_level"] and body["needs_restart"] == ["port"]
    assert store.get().log_level == "DEBUG"              # live: in use now
    assert store.get().port == 8765                      # needs a restart: still the old value...
    items = by_name(body)
    assert items["port"]["pending_restart"] is True and items["port"]["saved_value"] == 8800
    text = config.read_text(encoding="utf-8")
    assert "# keep this comment" in text and "# my settings" in text and "port = 8800" in text


def test_an_invalid_value_names_the_field_and_saves_nothing(system):
    client, _, config = system
    before = config.read_text(encoding="utf-8")
    response = client.patch("/api/v2/settings", json={"changes": {"job_workers": 99, "log_level": "DEBUG"}})
    assert response.status_code == 422
    problems = response.json()["error"]["details"]["problems"]
    assert problems[0]["field"] == "job_workers" and "16" in problems[0]["problem"]
    assert config.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("name, value", [("anthropic_api_key", "sk-ant-x"), ("workspaces", {}),
                                         ("timezone", "UTC"), ("no_such_setting", 1)])
def test_secrets_locked_and_env_set_settings_cannot_be_changed(system, name, value):
    client, _, config = system
    before = config.read_text(encoding="utf-8")
    response = client.patch("/api/v2/settings", json={"changes": {name: value}})
    assert response.status_code == 422
    assert response.json()["error"]["details"]["problems"][0]["field"] == name
    assert config.read_text(encoding="utf-8") == before


def test_a_stale_screen_gets_a_conflict_instead_of_overwriting(system):
    client, _, config = system
    tag = client.get("/api/v2/settings").headers["ETag"]
    config.write_text(config.read_text(encoding="utf-8") + "trash_days = 10\n", encoding="utf-8")   # edited by hand
    response = client.patch("/api/v2/settings", json={"changes": {"log_level": "DEBUG"}}, headers={"If-Match": tag})
    assert response.status_code == 409


def test_null_puts_a_setting_back_to_its_default(system):
    client, store, config = system
    response = client.patch("/api/v2/settings", json={"changes": {"job_workers": None}})
    assert response.status_code == 200
    assert "job_workers" not in config.read_text(encoding="utf-8")
    assert by_name(response.json())["job_workers"]["source"] == "default"


def test_status_says_whether_the_key_is_set_without_showing_it(make_api):
    api = make_api(anthropic_api_key=SecretStr("sk-ant-hidden-0000"))
    body = api.client.get("/api/v2/status").json()
    assert body["llm"]["key_present"] is True and "sk-ant-hidden" not in str(body)
    assert body["cost_today_usd"] == "0" or float(body["cost_today_usd"]) == 0
    assert body["version"] and body["time_zone"]
    assert make_api().client.get("/api/v2/status").json()["llm"]["key_present"] is False


def test_status_needs_the_token(api):
    assert api.client.get("/api/v2/status", headers={"Authorization": "Bearer wrong-token-000000"}).status_code == 401


def test_the_frontend_address_may_call_the_api_from_the_browser(api):
    preflight = api.client.options("/api/v2/tasks", headers={
        "Origin": FRONTEND, "Access-Control-Request-Method": "PATCH",
        "Access-Control-Request-Headers": "authorization,if-match,idempotency-key"})
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == FRONTEND
    response = api.client.get("/api/v2/tasks", headers={"Origin": FRONTEND})
    assert response.headers["access-control-allow-origin"] == FRONTEND
    assert "ETag" in response.headers["access-control-expose-headers"]
    # a refusal can be read too, so the page can say "token rejected" instead of "not reachable"
    refused = api.client.get("/api/v2/tasks", headers={"Origin": FRONTEND, "Authorization": "Bearer nope-nope-nope-0"})
    assert refused.status_code == 401 and refused.headers["access-control-allow-origin"] == FRONTEND


def test_other_websites_get_no_cors_answer(api):
    response = api.client.get("/api/v2/tasks", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("origin", ["https://example.com", "http://127.0.0.1:5173/path", "http://192.168.1.5:5173"])
def test_only_local_pages_can_be_allowed(origin):
    with pytest.raises(ValueError):
        Settings(cors_origins=[origin])
