import pytest

from assistant.settings import ENV_NAMES


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for env_name in ENV_NAMES.values():
        monkeypatch.delenv(env_name, raising=False)
