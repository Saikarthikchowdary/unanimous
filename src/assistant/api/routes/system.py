"""UI M1: what the Lumi frontend needs to connect and to show the backend's settings.

    status      GET   /status       version, LLM key present (never the key), default model, today's cost
    settings    GET   /settings     every setting: value, where it comes from, applies now or after a restart,
                                    whether the screen may change it (and why not)
                PATCH /settings     {"changes": {name: value}} -> checked as a whole, written to config.toml
                                    (comments kept), live ones apply at once; If-Match guards a stale screen

Rules (gap log U-B1..U-B4):
* Secrets are never returned or accepted: only whether they are set.
* A value set in .env, the environment or a --set override wins over config.toml, so the screen cannot
  change it (writing the file would do nothing). It says where to change it instead.
* Settings that decide access or where data lives (host, data folder, workspaces, hooks, CORS, which
  assistant may read which folder) are shown but not changed here: changing them from a web page would let
  a page widen its own access. Workspaces get their own screen (UI M3).
"""

import hashlib
import os
import re
import tempfile
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Literal, get_args, get_origin
from zoneinfo import ZoneInfo

import tomlkit
from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict

from assistant.api.errors import ApiError
from assistant.api.http import json_response
from assistant.api.schemas import PathLocate, WorkspaceAdd
from assistant.api.security import require_token
from assistant.boundary import is_inside
from assistant.settings import (LIVE_SETTINGS, SECRET_SETTINGS, Settings, SettingsError, check_file_values,
                                get_store, load_settings, setting_sources)

API_VERSION = "7.1.0"

# Shown, but never changed from a web page (see the module docstring).
LOCKED = {
    "host": "Decides who can reach the API; change it in config.toml and restart.",
    "data_dir": "Moving the data folder needs care (copy the folder first); change it in config.toml.",
    "seed_dir": "Used by the seed tests and import; change it in config.toml.",
    "workspaces": "Allowed folders have their own screen (Files), so every change is checked.",
    "hooks": "Hooks run programs on this computer; change them in config.toml.",
    "cors_origins": "Decides which web pages may call the API; change it in config.toml and restart.",
    "kb_access": "Decides which assistant may read which folder; change it in config.toml.",
}

GROUPS = [
    ("General", ["timezone", "log_level", "user_name", "user_aliases", "data_dir", "seed_dir"]),
    ("Local API", ["host", "port", "cors_origins", "rate_limit_per_minute", "max_request_kb", "workspaces",
                   "hooks"]),
    ("Data and retention", ["retention_days", "trash_days"]),
    ("Background jobs and uploads", ["job_workers", "job_max_attempts", "job_retry_base_seconds",
                                     "job_retry_max_seconds", "job_lease_seconds", "scheduler_tick_seconds",
                                     "max_upload_mb", "upload_expiry_hours"]),
    ("Models and cost", ["llm_timeout_seconds", "llm_max_retries", "llm_retry_wait_seconds",
                         "llm_retry_max_wait_seconds", "llm_retry_on", "llm_fallback_on", "llm_fallback_order",
                         "llm_max_output_tokens", "llm_effort", "llm_max_concurrent", "llm_context_tokens",
                         "llm_summary_model", "llm_warn_price_ratio"]),
    ("Documents", ["kb_embedding_model", "kb_reranker_model", "kb_chunk_chars", "kb_chunk_overlap",
                   "kb_candidates", "kb_top_k", "kb_min_relevance", "kb_max_file_mb", "kb_access",
                   "kb_conflict_overlap"]),
    ("Assistants and memory", ["wf_max_revisions", "wf_part_retries", "wf_min_parts_ok", "wf_segment_turns",
                               "wf_max_slides", "brand", "memory_learning", "memory_min_confidence",
                               "memory_stale_days", "memory_duplicate_overlap"]),
    ("Secrets", ["api_token", "anthropic_api_key"]),
]

LABELS = {
    "timezone": "Time zone", "log_level": "Log level", "user_name": "Your name (in meetings and mail)",
    "user_aliases": "Other names you go by", "data_dir": "Data folder", "seed_dir": "Seed data folder",
    "host": "API address", "port": "API port", "cors_origins": "Web pages allowed to call the API",
    "rate_limit_per_minute": "Requests per minute (limit)", "max_request_kb": "Largest request (KB)",
    "workspaces": "Allowed folders", "hooks": "Hooks (local scripts)",
    "retention_days": "Keep finished items (days)", "trash_days": "Keep items in Trash (days)",
    "job_workers": "Max parallel background jobs", "job_max_attempts": "Tries before a job gives up",
    "job_retry_base_seconds": "First wait before a retry (seconds)",
    "job_retry_max_seconds": "Longest wait between retries (seconds)",
    "job_lease_seconds": "A silent job counts as stopped after (seconds)",
    "scheduler_tick_seconds": "Check for due reminders every (seconds)", "max_upload_mb": "Largest upload (MB)",
    "upload_expiry_hours": "Remove unfinished uploads after (hours)",
    "llm_timeout_seconds": "Request time-out (seconds)", "llm_max_retries": "Extra tries on the same model",
    "llm_retry_wait_seconds": "First wait before a retry (seconds)",
    "llm_retry_max_wait_seconds": "Longest wait before a retry (seconds)",
    "llm_retry_on": "Retry on these failures", "llm_fallback_on": "Try another model on these failures",
    "llm_fallback_order": "Fallback models, in order", "llm_max_output_tokens": "Longest answer (tokens)",
    "llm_effort": "Model effort", "llm_max_concurrent": "Model calls at once",
    "llm_context_tokens": "Conversation history sent (tokens)", "llm_summary_model": "Model that shortens history",
    "llm_warn_price_ratio": "Warn when a model costs this many times more",
    "kb_embedding_model": "Meaning-search model (local)", "kb_reranker_model": "Re-ranking model (local)",
    "kb_chunk_chars": "Passage size (characters)", "kb_chunk_overlap": "Overlap between passages (characters)",
    "kb_candidates": "Candidates per search", "kb_top_k": "Passages given to the assistant",
    "kb_min_relevance": "Below this score: not in the documents", "kb_max_file_mb": "Largest file indexed (MB)",
    "kb_access": "Which assistant may read which folder", "kb_conflict_overlap": "How alike two statements must be",
    "wf_max_revisions": "Self-check revisions (at most)", "wf_part_retries": "Retries for a failed part",
    "wf_min_parts_ok": "Share of parts that must work", "wf_segment_turns": "Transcript turns per part",
    "wf_max_slides": "Most slides in a presentation", "brand": "Presentation brand",
    "memory_learning": "Learn from conversations", "memory_min_confidence": "Lowest confidence used in answers",
    "memory_stale_days": "Unconfirmed guesses expire after (days)",
    "memory_duplicate_overlap": "How alike two facts must be to merge",
    "api_token": "API token", "anthropic_api_key": "Anthropic API key",
}

SOURCE_NAMES = {"default": "default", "config file": "file", ".env file": ".env",
                "environment variable": "environment", "override": "command line"}
PRECEDENCE = ["Command line (--set)", "Environment variable", ".env file", "Settings file (config.toml)",
              "Built-in default"]


class SettingsChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: dict[str, object]


def _store(request: Request):
    return getattr(request.app.state, "settings_store", None) or get_store()


def _kind(name: str) -> dict:
    """What the screen needs to draw a field: kind, limits and choices."""
    field = Settings.model_fields[name]
    annotation, info = field.annotation, {}
    for item in field.metadata:
        for attr, key in (("ge", "min"), ("le", "max")):
            limit = getattr(item, attr, None)
            if isinstance(limit, (int, float)) and not isinstance(limit, bool):
                info[key] = limit
    text = str(annotation)
    if name in SECRET_SETTINGS:
        kind = "secret"
    elif "Literal" in text:
        kind = "choice"
        parts = get_args(annotation) if get_origin(annotation) is not Literal else (annotation,)
        info["choices"] = [c for part in parts if get_origin(part) is Literal for c in get_args(part)]
        info["nullable"] = type(None) in parts
    elif annotation is bool:
        kind = "boolean"
    elif annotation is int:
        kind = "integer"
    elif annotation is float:
        kind = "number"
    elif text.startswith("list[str]"):
        kind = "list"
    elif annotation in (str, Path):
        kind = "text"
    else:
        kind = "structured"
    return {"kind": kind, **info}


def _file_hash(path: Path) -> str:
    data = path.read_bytes() if path.exists() else b""
    return '"' + hashlib.sha256(data).hexdigest()[:16] + '"'


def _describe(request: Request) -> tuple[dict, str]:
    store = _store(request)
    running = store.get()
    sources = setting_sources(store.config_file, store.env_file, store.overrides)
    try:
        on_disk = load_settings(store.config_file, store.env_file, store.overrides)
        problem = None
    except SettingsError as exc:                   # someone saved a broken config.toml by hand
        on_disk, problem = running, str(exc)
    shown_running = running.model_dump(mode="json")
    shown_disk = on_disk.model_dump(mode="json")
    items = []
    for group, names in GROUPS:
        for name in names:
            source = SOURCE_NAMES.get(sources.get(name, "default"), "default")
            secret = name in SECRET_SETTINGS
            live = name in LIVE_SETTINGS
            if secret:
                reason = "Secrets are never shown or changed here; they live in .env."
            elif name in LOCKED:
                reason = LOCKED[name]
            elif source not in ("default", "file"):
                reason = f"Set in the {source}, which wins over the settings file; change it there."
            else:
                reason = None
            item = {"name": name, "label": LABELS.get(name, name.replace("_", " ").capitalize()), "group": group,
                    "value": None if secret else shown_running[name], "source": source,
                    "applies": "now" if live else "restart", "editable": reason is None, "locked_reason": reason,
                    **_kind(name)}
            if secret:
                item["present"] = getattr(running, name) is not None
            elif not live and shown_disk[name] != shown_running[name]:
                item["pending_restart"] = True          # saved, but the running backend still uses the old value
                item["saved_value"] = shown_disk[name]
            items.append(item)
    body = {"settings": items, "config_file": str(store.config_file), "precedence": PRECEDENCE,
            "file_problem": problem}
    return body, _file_hash(store.config_file)


def _write_config(path: Path, document) -> None:
    """Write a new file next to the old one, then swap: a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".config-", suffix=".toml")
    with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
        out.write(tomlkit.dumps(document))
    os.replace(temp, path)


def _folder_problem(folder: Path, settings: Settings, current: dict) -> str | None:
    """Why this folder may not become an allowed folder, or None. Checked on the server, never trusted
    from the page: an allowed folder is what the assistant, its tools and uploads may touch."""
    if not folder.is_absolute():
        return "give the full path of the folder, e.g. D:\\Work\\Alpha"
    if not folder.is_dir():
        return "that folder does not exist on this computer"
    real = folder.resolve()
    if real.parent == real:
        return "a whole drive is too wide; choose a folder inside it"
    if real == Path.home().resolve():
        return "your whole user folder is too wide; choose a folder inside it"
    data = settings.data_dir.expanduser().resolve()
    if is_inside(real, data) or is_inside(data, real):
        return "the assistant's own data folder cannot be an allowed folder"
    for name, root in current.items():
        if Path(root).expanduser().resolve() == real:
            return f"that folder is already allowed (as {name!r})"
    return None


def build_system_router() -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_token)])

    @router.get("/status", tags=["meta"], summary="What the app shell shows: key present, default model, cost today")
    def status(request: Request):
        svc = request.app.state.services
        current = request.app.state.settings_provider()
        zone = ZoneInfo(current.timezone)
        today = datetime.now(zone).date()
        start = datetime.combine(today, time(0), zone)
        cost_today = svc.store.llm.usage(start, start + timedelta(days=1), "model", zone)["total_cost_usd"]
        catalog = getattr(svc, "catalog", None)
        return json_response(200, {
            "version": API_VERSION, "api": "v2", "time_zone": current.timezone, "user_name": current.user_name,
            "llm": _key_status(current, catalog),
            "cost_today_usd": cost_today, "today": today.isoformat(),
            # UI M8: the dry-run banner and the approvals badge
            "dry_run": svc.trust.dry_run()["on"] if getattr(svc, "trust", None) else False,
            "pending_approvals": len(svc.trust.approvals("pending")) if getattr(svc, "trust", None) else 0,
        })

    @router.get("/settings", tags=["meta"], summary="Every setting, where it comes from, and when a change applies")
    def get_settings_view(request: Request):
        body, tag = _describe(request)
        return json_response(200, body, headers={"ETag": tag})

    @router.patch("/settings", tags=["meta"],
                  summary="Change safe settings (written to config.toml; live ones apply at once)")
    def change_settings(request: Request, body: SettingsChange, if_match: str | None = Header(default=None)):
        store = _store(request)
        if if_match is not None and if_match != _file_hash(store.config_file):
            raise ApiError(409, "conflict", "the settings file changed since this screen loaded it; "
                                            "load it again and redo your change")
        current, _ = _describe(request)
        by_name = {item["name"]: item for item in current["settings"]}
        problems = []
        for name in body.changes:
            item = by_name.get(name)
            if item is None:
                problems.append({"field": name, "problem": "unknown setting"})
            elif not item["editable"]:
                problems.append({"field": name, "problem": item["locked_reason"]})
        if problems:
            raise ApiError(422, "validation_error", "some settings cannot be changed here", problems=problems)

        path = store.config_file
        document = tomlkit.parse(path.read_bytes().decode("utf-8-sig")) if path.exists() else tomlkit.document()
        for name, value in body.changes.items():
            if value is None:
                document.pop(name, None)                # back to the built-in default
            else:
                document[name] = value
        file_values = document.unwrap()
        found = check_file_values(file_values, store.env_file, store.overrides)
        if found:
            problems = [{"field": name, "problem": text} for name, text in found.items()]
            raise ApiError(422, "validation_error", "some values are not valid; nothing was saved", problems=problems)

        _write_config(path, document)
        store.reload()

        changed = sorted(body.changes)
        result, tag = _describe(request)
        result.update({"saved": changed, "applied_now": [n for n in changed if n in LIVE_SETTINGS],
                       "needs_restart": [n for n in changed if n not in LIVE_SETTINGS]})
        return json_response(200, result, headers={"ETag": tag})

    # ---------------- allowed folders (UI M3, gap U-B8) ----------------
    def workspace_reply(request: Request):
        svc = request.app.state.services
        return json_response(200, svc.files.workspaces(), headers={"ETag": _file_hash(_store(request).config_file)})

    def change_workspaces(request: Request, if_match: str | None, change) -> None:
        store = _store(request)
        if if_match is not None and if_match != _file_hash(store.config_file):
            raise ApiError(409, "conflict", "the settings file changed since this screen loaded it; load it again")
        source = setting_sources(store.config_file, store.env_file, store.overrides).get("workspaces", "default")
        if source not in ("default", "config file"):
            raise ApiError(422, "validation_error", f"allowed folders are set in the {source}, which wins over "
                                                    "the settings file; change them there",
                           problems=[{"field": "workspaces", "problem": f"set in the {source}"}])
        path = store.config_file
        document = tomlkit.parse(path.read_bytes().decode("utf-8-sig")) if path.exists() else tomlkit.document()
        running = store.get()
        folders = {name: str(folder) for name, folder in running.workspaces.items()}
        change(folders)
        table = tomlkit.table()
        for name, folder in folders.items():
            table[name] = folder
        document["workspaces"] = table
        found = check_file_values(document.unwrap(), store.env_file, store.overrides)
        if found:
            raise ApiError(422, "validation_error", "that change is not valid; nothing was saved",
                           problems=[{"field": name, "problem": text} for name, text in found.items()])
        _write_config(path, document)
        store.reload()
        request.app.state.services.boundary.replace(load_settings(store.config_file, store.env_file,
                                                                  store.overrides).workspaces)

    @router.post("/files/workspaces", tags=["files"], summary="Allow one more folder (written to config.toml)")
    def add_workspace(request: Request, body: WorkspaceAdd, if_match: str | None = Header(default=None)):
        running = _store(request).get()
        folder = Path(os.path.expanduser(body.path.strip().strip('"')))
        problem = _folder_problem(folder, running, running.workspaces)
        name = body.name or re.sub(r"[^A-Za-z0-9_-]+", "-", folder.name).strip("-")[:40] or "folder"
        if problem is None and not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name):
            problem = "names use letters, digits, '-' or '_' (at most 40)"
        if problem is None and name in running.workspaces:
            if body.name:
                problem = f"the name {name!r} is taken; choose another"
            else:
                name = next(f"{name[:36]}-{n}" for n in range(2, 1000) if f"{name[:36]}-{n}" not in running.workspaces)
        if problem:
            raise ApiError(422, "validation_error", problem, problems=[{"field": "path", "problem": problem}])

        def add(folders):
            folders[name] = str(folder.resolve())
        change_workspaces(request, if_match, add)
        return workspace_reply(request)

    @router.delete("/files/workspaces/{name}", tags=["files"],
                   summary="Stop allowing a folder (nothing on disk is deleted)")
    def remove_workspace(request: Request, name: str, if_match: str | None = Header(default=None)):
        if name not in _store(request).get().workspaces:
            raise ApiError(404, "not_found", f"no allowed folder named {name!r}")

        def remove(folders):
            folders.pop(name, None)
        change_workspaces(request, if_match, remove)
        return workspace_reply(request)

    @router.post("/files/locate", tags=["files"],
                 summary="Is this full path inside an allowed folder? (judged by its text; nothing is opened)")
    def locate(request: Request, body: PathLocate):
        return json_response(200, request.app.state.services.boundary.locate(body.path))

    return router


def _key_status(current, catalog) -> dict:
    """Whether the key of the default model's provider is set (ANTHROPIC_API_KEY, or the gateway's key)."""
    if catalog is None:
        return {"key_present": current.anthropic_api_key is not None, "key_env": "ANTHROPIC_API_KEY",
                "default_model": None}
    from assistant.llm.keys import get_key

    default = catalog.default_model()
    model = catalog.llm.model(default)
    provider = catalog.llm.provider(model["provider"]) if model else None
    key_env = (provider or {}).get("key_env") or "ANTHROPIC_API_KEY"
    present = current.anthropic_api_key is not None if key_env == "ANTHROPIC_API_KEY" else get_key(key_env) is not None
    return {"key_present": present, "key_env": key_env, "default_model": default}
