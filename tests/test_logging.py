import json
import logging

from assistant.logging_setup import APP_LOGGER, LOG_FILE_NAME, apply_log_level, setup_logging
from assistant.settings import Settings
from tests.conftest import FAKE_KEY


def make_settings(tmp_path, **values) -> Settings:
    return Settings(data_dir=tmp_path / "data", **values)


def read_log_lines(settings: Settings) -> list[dict]:
    for handler in logging.getLogger(APP_LOGGER).handlers:
        handler.flush()
    text = (settings.logs_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_log_file_is_json_with_run_id(tmp_path, isolated_run):
    settings = make_settings(tmp_path)
    setup_logging(settings, console=False)

    logging.getLogger("assistant.demo").info("hello %s", "world")

    [line] = read_log_lines(settings)
    assert line["message"] == "hello world"
    assert line["level"] == "INFO"
    assert line["run_id"] == isolated_run.run_id


def test_secrets_never_reach_the_log_file(tmp_path):
    settings = make_settings(tmp_path, api_token="local-token-abcdef", anthropic_api_key=FAKE_KEY)
    setup_logging(settings, console=False)
    log = logging.getLogger("assistant.demo")

    log.info("key=%s token=%s", FAKE_KEY, "local-token-abcdef")
    try:
        raise ValueError(f"bad key {FAKE_KEY}")
    except ValueError:
        log.exception("failed")

    raw = (settings.logs_dir / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert FAKE_KEY not in raw
    assert "local-token-abcdef" not in raw


def test_odd_characters_survive_logging(tmp_path):
    settings = make_settings(tmp_path)
    setup_logging(settings, console=False)
    text = "केरल सूची · café · 🚀 · Ελληνικά"

    logging.getLogger("assistant.demo").info(text)

    assert read_log_lines(settings)[0]["message"] == text


def test_live_log_level_change_takes_effect(tmp_path):
    settings = make_settings(tmp_path, log_level="WARNING")
    setup_logging(settings, console=False)
    logger = logging.getLogger(APP_LOGGER)
    assert not logger.isEnabledFor(logging.DEBUG)

    apply_log_level(settings.model_copy(update={"log_level": "DEBUG"}))

    assert logger.isEnabledFor(logging.DEBUG)
