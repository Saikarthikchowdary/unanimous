import logging
import os
from pathlib import Path

import pytest

from assistant.settings import (
    SettingsError,
    SettingsStore,
    load_settings,
    require_anthropic_key,
    setting_sources,
)
from tests.conftest import FAKE_KEY


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def touch_later(path: Path) -> None:
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))


def test_defaults_when_nothing_is_configured(tmp_path):
    settings = load_settings(tmp_path / "none.toml", tmp_path / "none.env")
    assert settings.log_level == "INFO"
    assert settings.timezone == "Asia/Kolkata"
    assert settings.db_path == Path("data") / "assistant.db"


def test_order_config_then_env_file_then_environment_then_override(tmp_path, monkeypatch):
    config = write(tmp_path / "config.toml", 'log_level = "ERROR"\nretention_days = 10\nport = 9000\n')
    env = write(tmp_path / ".env", "ASSISTANT_RETENTION_DAYS=20\nASSISTANT_PORT=9001\n")
    monkeypatch.setenv("ASSISTANT_PORT", "9002")

    settings = load_settings(config, env, overrides={"log_level": "debug"})

    assert settings.log_level == "DEBUG"        # override beats config file
    assert settings.retention_days == 20        # .env beats config file
    assert settings.port == 9002                # environment beats .env


def test_sources_report_where_each_value_came_from(tmp_path, monkeypatch):
    config = write(tmp_path / "config.toml", 'log_level = "ERROR"\n')
    monkeypatch.setenv("ASSISTANT_PORT", "9002")

    sources = setting_sources(config, tmp_path / "none.env", overrides={"timezone": "UTC"})

    assert sources["log_level"] == "config file"
    assert sources["port"] == "environment variable"
    assert sources["timezone"] == "override"
    assert sources["data_dir"] == "default"


def test_typo_in_setting_name_suggests_the_right_one(tmp_path):
    config = write(tmp_path / "config.toml", 'log_levle = "INFO"\n')
    with pytest.raises(SettingsError, match="Did you mean 'log_level'"):
        load_settings(config, tmp_path / "none.env")


def test_bad_value_names_setting_value_and_source(tmp_path):
    config = write(tmp_path / "config.toml", 'timezone = "Asia/Kolkatta"\n')
    with pytest.raises(SettingsError) as error:
        load_settings(config, tmp_path / "none.env")
    message = str(error.value)
    assert "timezone" in message
    assert "Asia/Kolkatta" in message
    assert "config file" in message


def test_secret_in_config_file_is_refused(tmp_path):
    config = write(tmp_path / "config.toml", f'anthropic_api_key = "{FAKE_KEY}"\n')
    with pytest.raises(SettingsError, match="put it in .env") as error:
        load_settings(config, tmp_path / "none.env")
    assert FAKE_KEY not in str(error.value)


def test_secret_never_printed_in_errors_or_repr(tmp_path):
    env = write(tmp_path / ".env", f"ANTHROPIC_API_KEY={FAKE_KEY}\n")
    settings = load_settings(tmp_path / "none.toml", env)
    assert FAKE_KEY not in repr(settings)
    assert require_anthropic_key(settings) == FAKE_KEY


def test_missing_api_key_gives_clear_error(tmp_path):
    settings = load_settings(tmp_path / "none.toml", tmp_path / "none.env")
    with pytest.raises(SettingsError, match="ANTHROPIC_API_KEY is not set"):
        require_anthropic_key(settings)


def test_live_setting_changes_without_restart(tmp_path):
    config = write(tmp_path / "config.toml", 'log_level = "INFO"\n')
    store = SettingsStore(config, tmp_path / "none.env")

    write(config, 'log_level = "DEBUG"\n')
    touch_later(config)

    assert store.get().log_level == "DEBUG"


def test_restart_setting_is_not_applied_live(tmp_path, caplog):
    config = write(tmp_path / "config.toml", 'data_dir = "data"\n')
    store = SettingsStore(config, tmp_path / "none.env")

    write(config, 'data_dir = "D:/elsewhere"\n')
    touch_later(config)

    with caplog.at_level(logging.WARNING):
        assert store.get().data_dir == Path("data")
    assert "need a restart" in caplog.text


def test_broken_config_change_keeps_old_settings(tmp_path, caplog):
    config = write(tmp_path / "config.toml", 'log_level = "INFO"\n')
    store = SettingsStore(config, tmp_path / "none.env")

    write(config, 'log_level = "LOUD"\n')
    touch_later(config)

    with caplog.at_level(logging.ERROR):
        assert store.get().log_level == "INFO"
    assert "Config change ignored" in caplog.text


def test_a_config_file_saved_with_a_bom_is_read(tmp_path):
    """Notepad and PowerShell 5.1 (Set-Content -Encoding utf8) start the file with a BOM."""
    from assistant.settings import _read_toml
    config = tmp_path / "config.toml"
    config.write_bytes("\ufefftimezone = 'Asia/Kolkata'\n".encode("utf-8"))
    assert _read_toml(config)["timezone"] == "Asia/Kolkata"
