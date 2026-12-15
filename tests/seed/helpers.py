"""Small helpers shared by the seed tests."""

import json
import logging
import unicodedata
from pathlib import Path

from assistant.logging_setup import APP_LOGGER, LOG_FILE_NAME, setup_logging
from assistant.settings import Settings

TEXT_SUFFIXES = {".txt", ".md", ".json", ".csv", ".html", ".ics", ".bak", ""}


def split_lines(text: str) -> list[str]:
    """Split on real newlines only. str.splitlines() would also split on unusual characters
    such as U+2028 (line separator), which odd-character samples may contain on purpose."""
    return [line.rstrip("\r") for line in text.split("\n")]


def read_lines(path: Path) -> list[str]:
    return [line for line in split_lines(path.read_text(encoding="utf-8-sig")) if line.strip()]


def searchable_word(text: str) -> str | None:
    """The longest word made only of letters, combining marks and digits (works for any script)."""
    words, current = [], ""
    for char in text:
        if unicodedata.category(char)[0] in "LMN":
            current += char
        else:
            words.append(current)
            current = ""
    words.append(current)
    words = [w for w in words if len(w) >= 3]
    return max(words, key=len) if words else None


def text_files(root: Path, max_bytes: int = 1_000_000):
    """Every small text-like file under root, including hidden ones."""
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES and path.stat().st_size <= max_bytes:
            yield path


def start_logging(tmp_path: Path) -> Settings:
    settings = Settings(data_dir=tmp_path / "data")
    setup_logging(settings, console=False)
    return settings


def log_file_text(settings: Settings) -> str:
    for handler in logging.getLogger(APP_LOGGER).handlers:
        handler.flush()
    return (settings.logs_dir / LOG_FILE_NAME).read_text(encoding="utf-8")


def log_messages(settings: Settings) -> list[str]:
    return [json.loads(line)["message"] for line in split_lines(log_file_text(settings)) if line]
