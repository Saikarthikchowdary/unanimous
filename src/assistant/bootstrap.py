"""Start-up wiring: the one place that connects settings, observability and logging.

Every entry point (the CLI now, the API server in M3, workers in M4) calls start() first.
"""

import logging

from assistant import observability
from assistant.logging_setup import apply_log_level, setup_logging
from assistant.settings import Settings, get_store, init_settings

logger = logging.getLogger(__name__)


def start(command: str, config_file="config.toml", env_file=".env", overrides=None,
          console_logs: bool = True) -> Settings:
    settings = init_settings(config_file, env_file, overrides)       # 1. settings (fails fast if invalid)
    _use_env_file(env_file)                                          #    M5: where model keys are read from
    observability.start_run(settings.runs_dir, command=command)      # 2. a new run id + run folder
    setup_logging(settings, console=console_logs)                    # 3. logging (knows the run id)
    get_store().on_change(apply_log_level)                           # 4. live log-level changes
    logger.debug("Started %s, run %s", command, observability.current_run_id())
    return settings


def _use_env_file(env_file) -> None:
    from assistant.llm.keys import use_env_file    # imports only the small keys module (no LangChain)

    use_env_file(env_file)


def open_data(settings: Settings):
    """Open the database, upgrading it first if this release has a newer schema (with a backup)."""
    from assistant.storage import open_store

    return open_store(settings.db_path, settings.backups_dir)
