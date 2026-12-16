"""API keys: read ONLY from environment variables or the .env file, at the moment they are needed.

* Never stored in code, in the database (the catalog keeps only the variable's NAME), or in logs.
* Every key read is registered with assistant.redact, so if it ever appears in an error message,
  a log line or a recorded request, it is replaced by ***.
* No endpoint returns a key; the API only says whether one is set ("key_present").
"""

import os
from pathlib import Path

from dotenv import dotenv_values

from assistant.redact import register_secret

_env_file = Path(".env")


def use_env_file(path) -> None:
    """Which .env file to read (the CLI and `assistant serve` pass the one they were started with)."""
    global _env_file
    _env_file = Path(path)


def get_key(env_name: str | None) -> str | None:
    """The key in environment variable env_name (or the .env file); None when it is not set."""
    if not env_name:
        return None
    value = os.environ.get(env_name)
    if not value and _env_file.exists():
        value = dotenv_values(_env_file).get(env_name)
    value = (value or "").strip() or None
    register_secret(value)
    return value
