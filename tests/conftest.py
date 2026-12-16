import logging
import os
import tomllib
from pathlib import Path

import pytest

from assistant import observability, settings
from assistant.logging_setup import APP_LOGGER
from assistant.settings import ENV_NAMES

FAKE_KEY = "sk-ant-FAKE-test-key-0000"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def find_seed_dir() -> Path:
    """Where the real seed data is on THIS machine (read-only; nothing else from config is used).

    1. ASSISTANT_SEED_DIR environment variable
    2. seed_dir in the project's config.toml
    3. ./seed-data
    """
    if os.environ.get("ASSISTANT_SEED_DIR"):
        return Path(os.environ["ASSISTANT_SEED_DIR"])
    config = PROJECT_ROOT / "config.toml"
    try:
        with config.open("rb") as file:
            value = tomllib.load(file).get("seed_dir")
        if value:
            path = Path(value)
            return path if path.is_absolute() else PROJECT_ROOT / path
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return PROJECT_ROOT / "seed-data"


# Worked out once, before any test removes ASSISTANT_* environment variables.
SEED_DIR = find_seed_dir()


def pytest_report_header(config):
    found = "found" if SEED_DIR.is_dir() else "NOT found - seed tests will be skipped"
    return f"seed data: {SEED_DIR} ({found})"


@pytest.fixture
def seed_dir() -> Path:
    if not SEED_DIR.is_dir():
        pytest.skip(f"seed data not found at {SEED_DIR} (set seed_dir in config.toml)")
    return SEED_DIR


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch, tmp_path):
    """Tests never see the real API key or ASSISTANT_* variables of this machine - nor the project's
    real .env file (M5 reads model keys from it): keys are read from an empty file instead."""
    for env_name in ENV_NAMES.values():
        monkeypatch.delenv(env_name, raising=False)
    from assistant.llm import keys

    monkeypatch.setattr(keys, "_env_file", tmp_path / "no-such.env")


@pytest.fixture(autouse=True)
def isolated_run(tmp_path):
    """Every test records into its own temporary runs folder, never into real data/."""
    recorder = observability.start_run(tmp_path / "runs", command="pytest")
    yield recorder
    observability._recorder = None
    settings._store = None


@pytest.fixture
def store(tmp_path):
    """A fresh, fully migrated database in a temp folder. Never the real data/assistant.db."""
    from assistant.storage import open_store

    data_store = open_store(tmp_path / "data" / "assistant.db", tmp_path / "data" / "backups")
    yield data_store
    data_store.close()


API_TOKEN = "test-token-0123456789abcdef"


@pytest.fixture
def make_api(tmp_path, store):
    """Build the local API in memory (no network, no real data). make_api(**settings) -> api with
    .client (token already set), .services, .holder["settings"] (swap it to change live settings),
    .workspace (an empty folder named as the 'work' workspace).
    M4: make_api(clock=FakeClock(...)) to control time; background_hooks=True to send hook
    deliveries through the job queue (as `assistant serve` does).
    M6: knowledge_models=FakeModels() for document search without the real (downloaded) models."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from assistant.api import create_app
    from assistant.services.container import build_services
    from assistant.settings import Settings

    made = []

    def make(*, clock=None, background_hooks=False, llm_sleep=None, knowledge_models=None, **overrides):
        workspace = tmp_path / "files" / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        values = {"data_dir": tmp_path / "data", "workspaces": {"work": workspace}, **overrides}
        holder = {"settings": Settings(**values)}
        services = build_services(holder["settings"], store, background_hooks=background_hooks, clock=clock,
                                  settings_provider=lambda: holder["settings"],
                                  llm_sleep=llm_sleep or (lambda seconds: None),
                                  knowledge_models=knowledge_models)
        app = create_app(services, lambda: holder["settings"], API_TOKEN)
        client = TestClient(app, base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {API_TOKEN}"})
        api = SimpleNamespace(client=client, services=services, holder=holder, workspace=workspace,
                              root=tmp_path, app=app)
        made.append(api)
        return api

    yield make
    for api in made:
        api.services.close()


@pytest.fixture
def api(make_api):
    return make_api()


@pytest.fixture(autouse=True)
def close_log_handlers():
    """Release log files after each test (Windows cannot delete open files)."""
    yield
    logger = logging.getLogger(APP_LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


@pytest.fixture
def make_llm(make_api):
    """M5: the API with scripted models only (no live model, no waiting between retries).
    make_llm(clock=..., **settings) -> api with .script (add steps per model), .sleeps (every wait the
    gateway asked for) and .settings(**changes) (change live settings). Models: fake-big (default),
    fake-mid (same provider "fakeco"), fake-small (provider "otherco"); fallback order fake-mid, fake-small."""
    from assistant.llm.fake import FAKE_FALLBACK_ORDER, Script, install

    def make(**overrides):
        sleeps = []
        api = make_api(llm_sleep=sleeps.append, **{"llm_fallback_order": FAKE_FALLBACK_ORDER, **overrides})
        script = Script()
        install(api.services, script)
        api.script, api.sleeps = script, sleeps

        def change(**values):
            api.holder["settings"] = api.holder["settings"].model_copy(update=values)

        api.settings = change
        return api

    return make


@pytest.fixture
def llm(make_llm):
    return make_llm()
