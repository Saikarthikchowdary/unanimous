import logging

import pytest

from assistant import observability, settings
from assistant.logging_setup import APP_LOGGER
from assistant.settings import ENV_NAMES

FAKE_KEY = "sk-ant-FAKE-test-key-0000"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """Tests never see the real API key or ASSISTANT_* variables of this machine."""
    for env_name in ENV_NAMES.values():
        monkeypatch.delenv(env_name, raising=False)


@pytest.fixture(autouse=True)
def isolated_run(tmp_path):
    """Every test records into its own temporary runs folder, never into real data/."""
    recorder = observability.start_run(tmp_path / "runs", command="pytest")
    yield recorder
    observability._recorder = None
    settings._store = None


@pytest.fixture(autouse=True)
def close_log_handlers():
    """Release log files after each test (Windows cannot delete open files)."""
    yield
    logger = logging.getLogger(APP_LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
