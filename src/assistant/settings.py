"""Application settings: where they come from, which one wins, and live reload."""

import difflib
import re
import logging
import os
import tomllib
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator, model_validator

logger = logging.getLogger(__name__)


class SettingsError(Exception):
    """A setting is missing or has a value we cannot use."""


# Things a hook can be told about (see assistant/hooks.py). "task.*" or "*" match several.
HOOK_EVENTS = {
    "task.created", "task.updated", "task.completed", "task.reopened", "task.deleted", "task.undeleted",
    "event.created", "event.updated", "event.deleted", "event.undeleted", "event.occurrence_changed",
    # M4: things that happen in the background
    "reminder.due", "briefing.ready", "job.dead",
}
_NAME_PATTERN = r"^[A-Za-z0-9_-]{1,40}$"

# M5: kinds of model-call failure (assistant/llm/errors.py says which error is which kind).
LLM_FAILURE_KINDS = {
    "timeout", "rate_limit", "overloaded", "server_error", "connection", "bad_response",   # often pass
    "credit", "auth", "no_key",                         # this provider cannot be used at all right now
    "model_not_found", "refusal", "bad_request", "unknown",
}


class HookConfig(BaseModel):
    """One local script to tell about changes. Example in config.toml:

        [[hooks]]
        name = "on-task-done"
        events = ["task.completed"]
        command = ["python", 'C:\\scripts\\task_done.py']
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=_NAME_PATTERN)
    events: list[str] = Field(min_length=1)
    command: list[str] = Field(min_length=1)
    timeout_seconds: int = Field(default=10, ge=1, le=300)

    @field_validator("events")
    @classmethod
    def _known_events(cls, values: list[str]) -> list[str]:
        for value in values:
            prefix = value[:-1] if value.endswith("*") else None
            if value not in HOOK_EVENTS and not (prefix is not None and any(e.startswith(prefix) for e in HOOK_EVENTS)):
                raise ValueError(f"unknown hook event {value!r}; known: {sorted(HOOK_EVENTS)}")
        return values


class LlmGatewayConfig(BaseModel):
    """A company AI gateway that speaks the OpenAI format (one key, one address, many models).
    Example in config.toml (the key itself goes in .env under key_env):

        [llm_gateway]
        base_url = "https://ai-gateway.example.com/v1"
        key_env = "LLM_GATEWAY_API_KEY"
        models = ["@anthropic/claude-opus-5-5", "@anthropic/claude-haiku-5-5"]

    At start-up the gateway and its models are added to the model catalog (prices and tiers are
    copied from the matching Claude model when the name ends with one)."""
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(default="gateway", pattern=r"^[a-z0-9_-]{1,40}$")
    base_url: str = Field(pattern=r"^https?://[^\s]+$")
    key_env: str = Field(default="LLM_GATEWAY_API_KEY", pattern=r"^[A-Z][A-Z0-9_]{1,99}$")
    models: list[str] = Field(min_length=1)

    @field_validator("models")
    @classmethod
    def _model_names(cls, value: list[str]) -> list[str]:
        for name in value:
            if not re.match(r"^[A-Za-z0-9@._:/-]{1,100}$", name):
                raise ValueError(f"model {name!r}: letters, digits and @ . _ : / - only")
        return value


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    data_dir: Path = Path("data")
    seed_dir: Path = Path("seed-data")
    timezone: str = "Asia/Kolkata"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    retention_days: int = Field(default=365, ge=1, le=3650)
    trash_days: int = Field(default=30, ge=1, le=365)
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    # UI M1: web pages that may call the API from the browser (the Lumi frontend's address). Only pages on
    # this computer are accepted; the built frontend served by the API itself needs no entry.
    cors_origins: list[str] = ["http://127.0.0.1:5173", "http://localhost:5173"]
    # --- M3: local API ---
    workspaces: dict[str, Path] = {}         # name -> folder the assistant may touch (nothing else)
    hooks: list[HookConfig] = []
    rate_limit_per_minute: int = Field(default=300, ge=1, le=100_000)
    max_request_kb: int = Field(default=1024, ge=1, le=102_400)
    # --- M4: background jobs, uploads ---
    job_workers: int = Field(default=2, ge=1, le=16)              # background jobs running at once
    job_max_attempts: int = Field(default=5, ge=1, le=20)         # then the job is "dead"
    job_retry_base_seconds: int = Field(default=30, ge=1, le=3600)  # first wait; doubles each time
    job_retry_max_seconds: int = Field(default=3600, ge=1, le=86_400)
    job_lease_seconds: int = Field(default=60, ge=10, le=3600)    # a job not heard from this long was interrupted
    scheduler_tick_seconds: int = Field(default=5, ge=1, le=60)
    max_upload_mb: int = Field(default=200, ge=1, le=10_240)
    upload_expiry_hours: int = Field(default=24, ge=1, le=720)     # unfinished uploads are removed after this
    # --- M5: LLM gateway (see docs/m5-design.md) ---
    llm_max_retries: int = Field(default=2, ge=0, le=10)                 # extra tries on the SAME model
    llm_retry_wait_seconds: float = Field(default=2.0, ge=0, le=600)     # first wait; doubles each retry
    llm_retry_max_wait_seconds: float = Field(default=30.0, ge=0, le=3600)
    llm_timeout_seconds: float = Field(default=60.0, ge=1, le=900)        # one call, or the gap between streamed pieces
    llm_retry_on: list[str] = ["timeout", "rate_limit", "overloaded", "server_error", "connection", "bad_response"]
    llm_fallback_on: list[str] = ["timeout", "rate_limit", "overloaded", "server_error", "connection",
                                  "bad_response", "credit", "auth", "no_key", "model_not_found", "refusal",
                                  "unknown"]
    llm_fallback_order: list[str] = ["claude-sonnet-5-5", "claude-haiku-5-5"]   # tried in this order
    llm_max_output_tokens: int = Field(default=16000, ge=256, le=128_000)
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None   # None: the model's own default
    llm_max_concurrent: int = Field(default=4, ge=1, le=32)               # model calls at once (work limiter)
    llm_context_tokens: int = Field(default=8000, ge=500, le=500_000)     # conversation history sent, at most
    llm_summary_model: str = "claude-haiku-5-5"                           # shortens long conversations
    llm_warn_price_ratio: float = Field(default=1.5, ge=1.0, le=100.0)    # "notably more expensive"
    llm_gateway: LlmGatewayConfig | None = None    # a company AI gateway (OpenAI format); see config.example.toml
    # --- M6: knowledge and RAG (see docs/m6-design.md) ---
    kb_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"   # meaning-based search (local)
    kb_reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"      # re-ranks what was found (local)
    kb_chunk_chars: int = Field(default=1200, ge=200, le=8000)           # passage size when indexing
    kb_chunk_overlap: int = Field(default=150, ge=0, le=2000)            # characters repeated between passages
    kb_candidates: int = Field(default=30, ge=5, le=200)                 # found by EACH search before re-ranking
    kb_top_k: int = Field(default=6, ge=1, le=30)                        # passages given to the assistant
    # below this re-ranker score: "not in the documents". Measured on the default cross-encoder:
    # unrelated questions score <= 0.001, real answers in other words ~0.05 (gap log G85).
    kb_min_relevance: float = Field(default=0.02, ge=0.0, le=1.0)
    kb_max_file_mb: int = Field(default=50, ge=1, le=2048)               # bigger files are listed, not read
    kb_access: dict[str, list[str]] = {}       # assistant -> workspaces it may search; missing = all workspaces
    kb_conflict_overlap: float = Field(default=0.5, ge=0.1, le=1.0)      # how alike two statements must be
    # --- M7: multi-step assistants and long-term memory (see docs/m7-design.md) ---
    user_name: str = ""                     # who "I" is in transcripts and mail (their commitments become tasks)
    user_aliases: list[str] = []            # other names the user goes by ("Meera I.", "MI")
    wf_max_revisions: int = Field(default=2, ge=0, le=5)                 # self-check: critique + revise at most
    wf_part_retries: int = Field(default=1, ge=0, le=3)                  # parallel parts: failed ones tried again
    wf_min_parts_ok: float = Field(default=0.6, ge=0.0, le=1.0)         # below this share of parts: the run fails
    wf_segment_turns: int = Field(default=40, ge=2, le=500)              # transcript turns per parallel part
    wf_max_slides: int = Field(default=12, ge=3, le=40)
    brand: str = "default"                  # presentations: a brand file in data/brands/<name>.toml (or built in)
    memory_learning: bool = True            # learn facts about the user from conversations (off: only on request)
    memory_min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)    # below this a fact is not used in answers
    memory_stale_days: int = Field(default=180, ge=7, le=3650)           # unconfirmed guesses older than this expire
    memory_duplicate_overlap: float = Field(default=0.8, ge=0.3, le=1.0) # how alike two facts must be to merge
    api_token: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None

    @field_validator("llm_retry_on", "llm_fallback_on")
    @classmethod
    def _known_failure_kinds(cls, values: list[str]) -> list[str]:
        unknown = [v for v in values if v not in LLM_FAILURE_KINDS]
        if unknown:
            raise ValueError(f"unknown failure kind(s) {unknown}; known: {sorted(LLM_FAILURE_KINDS)}")
        return values

    @field_validator("llm_fallback_order")
    @classmethod
    def _model_names(cls, values: list[str]) -> list[str]:
        for value in values:
            if not re.fullmatch(r"[A-Za-z0-9@._:/-]{1,100}", value):
                raise ValueError(f"not a model id: {value!r}")
        return values

    @field_validator("kb_access")
    @classmethod
    def _access_names(cls, value: dict) -> dict:
        for assistant, workspaces in value.items():
            for name in [assistant, *workspaces]:
                if not re.fullmatch(_NAME_PATTERN, name):
                    raise ValueError(f"kb_access: {name!r} is not a valid name")
        return value

    @field_validator("kb_embedding_model", "kb_reranker_model")
    @classmethod
    def _local_model_names(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,80}/[A-Za-z0-9._-]{1,100}", value):
            raise ValueError(f"not a model name like 'owner/name': {value!r}")
        return value

    @model_validator(mode="after")
    def _overlap_smaller_than_chunk(self):
        if self.kb_chunk_overlap >= self.kb_chunk_chars // 2:
            raise ValueError("kb_chunk_overlap must be less than half of kb_chunk_chars")
        return self

    @field_validator("cors_origins")
    @classmethod
    def _local_origins(cls, values: list[str]) -> list[str]:
        for value in values:
            match = re.fullmatch(r"https?://(127\.0\.0\.1|localhost|\[::1\])(:\d{1,5})?", value)
            if not match:
                raise ValueError(f"{value!r}: only pages on this computer are allowed, "
                                 "e.g. 'http://127.0.0.1:5173' (scheme, host and port, no path)")
        return values

    @field_validator("log_level", mode="before")
    @classmethod
    def _uppercase_level(cls, value):
        return value.upper() if isinstance(value, str) else value

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("unknown time zone (a valid example: 'Asia/Kolkata')")
        return value

    @field_validator("workspaces")
    @classmethod
    def _workspace_names(cls, value: dict) -> dict:
        for name in value:
            if not re.fullmatch(_NAME_PATTERN, name):
                raise ValueError(f"workspace name {name!r}: use letters, digits, '-' or '_' (max 40)")
        return value

    @property
    def db_path(self) -> Path:
        return self.data_dir / "assistant.db"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"


LIVE_SETTINGS = {"log_level", "timezone", "workspaces", "retention_days", "trash_days", "rate_limit_per_minute", "max_request_kb",
                 "job_workers", "job_max_attempts", "job_retry_base_seconds", "job_retry_max_seconds",
                 "max_upload_mb", "upload_expiry_hours",
                 # M5: every LLM setting applies to the next model call
                 "llm_max_retries", "llm_retry_wait_seconds", "llm_retry_max_wait_seconds", "llm_timeout_seconds",
                 "llm_retry_on", "llm_fallback_on", "llm_fallback_order", "llm_max_output_tokens", "llm_effort",
                 "llm_max_concurrent", "llm_context_tokens", "llm_summary_model", "llm_warn_price_ratio",
                 # M6: used by the next search or the next indexing run (models: after restart)
                 "kb_chunk_chars", "kb_chunk_overlap", "kb_candidates", "kb_top_k", "kb_min_relevance",
                 "kb_max_file_mb", "kb_access", "kb_conflict_overlap",
                 # M7: used by the next run step or the next memory job
                 "user_name", "user_aliases", "wf_max_revisions", "wf_part_retries", "wf_min_parts_ok",
                 "wf_segment_turns", "wf_max_slides", "brand", "memory_learning", "memory_min_confidence",
                 "memory_stale_days", "memory_duplicate_overlap"}
SECRET_SETTINGS = {"api_token", "anthropic_api_key"}

ENV_NAMES = {name: f"ASSISTANT_{name.upper()}" for name in Settings.model_fields}
ENV_NAMES["anthropic_api_key"] = "ANTHROPIC_API_KEY"


def _read_toml(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        # utf-8-sig: Notepad and PowerShell 5.1 put a BOM at the start, which TOML itself refuses
        values = tomllib.loads(path.read_bytes().decode("utf-8-sig"))
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{path} is not valid TOML: {exc}") from None

    problems = []
    for key in values:
        if key in SECRET_SETTINGS:
            problems.append(f"'{key}' is a secret and must not be in {path.name}; put it in .env")
        elif key not in Settings.model_fields:
            match = difflib.get_close_matches(key, Settings.model_fields, n=1)
            hint = f" Did you mean '{match[0]}'?" if match else ""
            problems.append(f"unknown setting '{key}' in {path.name}.{hint}")
    if problems:
        raise SettingsError("Problems in config file:\n  - " + "\n  - ".join(problems))
    return values


def _pick_env(source) -> dict:
    return {field: source[env] for field, env in ENV_NAMES.items() if source.get(env)}


def _explain(exc: ValidationError, origin: dict) -> str:
    lines = ["Some settings are invalid:"]
    for error in exc.errors():
        name = str(error["loc"][0]) if error["loc"] else "?"
        shown = "***" if name in SECRET_SETTINGS else repr(error.get("input"))
        source = origin.get(name, "default")
        lines.append(f"  - {name} = {shown} (from {source}): {error['msg']}")
    return "\n".join(lines)


def _merge_layers(config_file, env_file, overrides) -> tuple[dict, dict]:
    """Merge every source, lowest priority first; later layers overwrite earlier ones."""
    layers = [
        ("config file", _read_toml(Path(config_file))),
        (".env file", _pick_env(dotenv_values(env_file))),
        ("environment variable", _pick_env(os.environ)),
        ("override", dict(overrides or {})),
    ]
    merged, origin = {}, {}
    for source_name, values in layers:
        for key, value in values.items():
            merged[key] = value
            origin[key] = source_name
    return merged, origin


def check_file_values(file_values: dict, env_file=".env", overrides=None) -> dict[str, str]:
    """UI M1: would these config-file values give valid settings (with .env, the environment and
    overrides on top, as at start-up)? Returns {setting: problem}; empty when all is well."""
    merged = dict(file_values)
    for values in (_pick_env(dotenv_values(env_file)), _pick_env(os.environ), dict(overrides or {})):
        merged.update(values)
    try:
        Settings(**merged)
    except ValidationError as exc:
        problems = {}
        for error in exc.errors():
            name = str(error["loc"][0]) if error["loc"] else "_"
            problems.setdefault(name, error["msg"].removeprefix("Value error, "))
        return problems
    return {}


def setting_sources(config_file="config.toml", env_file=".env", overrides=None) -> dict:
    """Which source each setting's value came from ("default" if none set it)."""
    _, origin = _merge_layers(config_file, env_file, overrides)
    return {name: origin.get(name, "default") for name in Settings.model_fields}


def load_settings(config_file="config.toml", env_file=".env", overrides=None) -> Settings:
    merged, origin = _merge_layers(config_file, env_file, overrides)
    try:
        return Settings(**merged)
    except ValidationError as exc:
        raise SettingsError(_explain(exc, origin)) from None


def require_anthropic_key(settings: Settings) -> str:
    if settings.anthropic_api_key is None:
        raise SettingsError(
            "ANTHROPIC_API_KEY is not set. Add it to your .env file (see .env.example) and start again."
        )
    return settings.anthropic_api_key.get_secret_value()


class SettingsStore:
    """Holds the current settings and reloads config.toml when the file changes."""

    def __init__(self, config_file="config.toml", env_file=".env", overrides=None):
        self.config_file = Path(config_file)
        self.env_file = Path(env_file)
        self.overrides = dict(overrides or {})
        self._settings = load_settings(self.config_file, self.env_file, self.overrides)
        self._mtime = self._config_mtime()
        self._listeners = []

    def on_change(self, listener) -> None:
        """Call listener(new_settings) whenever a live setting changes."""
        self._listeners.append(listener)

    def _config_mtime(self) -> int | None:
        return self.config_file.stat().st_mtime_ns if self.config_file.exists() else None

    def get(self) -> Settings:
        if self._config_mtime() != self._mtime:
            self.reload()
        return self._settings

    def reload(self) -> None:
        self._mtime = self._config_mtime()
        try:
            new = load_settings(self.config_file, self.env_file, self.overrides)
        except SettingsError as exc:
            logger.error("Config change ignored, keeping previous settings. %s", exc)
            return

        changed = {n for n in Settings.model_fields if getattr(new, n) != getattr(self._settings, n)}
        live = changed & LIVE_SETTINGS
        needs_restart = changed - LIVE_SETTINGS

        if live:
            self._settings = self._settings.model_copy(update={n: getattr(new, n) for n in live})
            logger.info("Settings updated live: %s", sorted(live))
            for listener in self._listeners:
                listener(self._settings)
        if needs_restart:
            logger.warning("Changed but need a restart to apply: %s", sorted(needs_restart))


_store: SettingsStore | None = None


def init_settings(config_file="config.toml", env_file=".env", overrides=None) -> Settings:
    global _store
    _store = SettingsStore(config_file, env_file, overrides)
    return _store.get()


def get_store() -> SettingsStore:
    if _store is None:
        init_settings()
    return _store


def get_settings() -> Settings:
    return get_store().get()
