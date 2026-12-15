"""Logging for people (console text) and for tools (JSON lines in a file), with secrets masked."""

import json
import logging
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler

from assistant import observability
from assistant.redact import redact, redact_text, register_secret
from assistant.settings import Settings

APP_LOGGER = "assistant"
LOG_FILE_NAME = "assistant.log"


class TextFormatter(logging.Formatter):
    """Human-readable lines for the console."""

    def __init__(self):
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


class JsonFormatter(logging.Formatter):
    """One JSON object per line, easy for tools (and grep) to read."""

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "run_id": observability.current_run_id(),
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(redact(entry), ensure_ascii=False)


def setup_logging(settings: Settings, console: bool = True) -> None:
    for secret in (settings.api_token, settings.anthropic_api_key):
        if secret is not None:
            register_secret(secret.get_secret_value())

    logger = logging.getLogger(APP_LOGGER)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(settings.log_level)

    settings.logs_dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        settings.logs_dir / LOG_FILE_NAME, maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    logger.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(TextFormatter())
        logger.addHandler(console_handler)


def apply_log_level(settings: Settings) -> None:
    """Listener for live settings changes: adjust the level without a restart."""
    logging.getLogger(APP_LOGGER).setLevel(settings.log_level)
