"""Event hooks: tell the user's own local scripts when tasks or events change.

Each hook in config.toml names the events it wants and a command to run:

    [[hooks]]
    name = "on-task-done"
    events = ["task.completed"]           # or "task.*", or "*" for everything
    command = ["python", 'C:\\scripts\\task_done.py']

How a script is told (rules, also in docs/m3-design.md):
* The command runs WITHOUT a shell (no surprises from quotes or "&&"), with the event as JSON on
  standard input and its name in the ASSISTANT_EVENT environment variable.
* Secrets (API key, API token, anything secret-looking) are removed from the script's environment.
* Scripts run in the background, so a slow script never slows down the request that caused it.
* Every delivery is written down first (status "pending"), then marked "delivered" or "failed"
  with the exit code and the end of the error output. GET /api/v2/hooks/deliveries shows them.
* The delivery's number is in ASSISTANT_DELIVERY_ID, so a script can notice a repeat.
* Hooks can only be configured in config.toml, never through the API, so nobody on the API can
  make the assistant run a program.
* M4: when the app runs (`assistant serve`) each delivery is a job on the queue (kind hook.deliver).
  A script that fails is tried again after a growing wait (status "retrying"); after the last
  attempt the delivery is "failed" and the job is dead (shown to the user, retried only by hand).
  Because a job may run twice (the app stopped half-way), a script can be told the same event
  twice - the same ASSISTANT_DELIVERY_ID tells it so. Tests and demos deliver at once, in order.
"""

import json
import logging
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

from assistant import observability
from assistant.domain import utc_now
from assistant.redact import is_sensitive_name, redact_text
from assistant.settings import ENV_NAMES, SECRET_SETTINGS, HookConfig

logger = logging.getLogger(__name__)

_SECRET_ENV = {ENV_NAMES[name] for name in SECRET_SETTINGS}


def matches(pattern: str, event: str) -> bool:
    return pattern == event or pattern == "*" or (pattern.endswith("*") and event.startswith(pattern[:-1]))


def script_environment(event: str, delivery_id: int | None = None) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _SECRET_ENV and not is_sensitive_name(k)}
    env["ASSISTANT_EVENT"] = event
    if delivery_id is not None:
        env["ASSISTANT_DELIVERY_ID"] = str(delivery_id)
    return env


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value.isoformat() if hasattr(value, "isoformat") else value


class HookDispatcher:
    def __init__(self, hooks: list[HookConfig], log, background: bool = True, enqueue=None):
        """enqueue: M4, a function(delivery_id, hook_name) that puts a delivery on the job queue.
        Without it: background=True runs scripts in two threads (M3), False runs them at once."""
        self.hooks = list(hooks)
        self.log = log
        self.enqueue = enqueue
        self._pool = (ThreadPoolExecutor(max_workers=2, thread_name_prefix="hook")
                      if background and enqueue is None else None)

    def describe(self) -> list[dict]:
        return [{"name": h.name, "events": h.events, "timeout_seconds": h.timeout_seconds} for h in self.hooks]

    def find(self, name: str | None) -> HookConfig | None:
        return next((hook for hook in self.hooks if hook.name == name), None)

    def notify(self, event: str, record: dict) -> list[int]:
        """Record and start a delivery for every hook that wants this event."""
        payload = {"event": event, "occurred_at": utc_now().isoformat(), "record": _jsonable(record)}
        delivery_ids = []
        for hook in self.hooks:
            if not any(matches(pattern, event) for pattern in hook.events):
                continue
            delivery_id = self.log.add(hook.name, event, payload)
            delivery_ids.append(delivery_id)
            if self.enqueue is not None:
                self.enqueue(delivery_id, hook.name)
            elif self._pool is None:
                self._deliver(hook, delivery_id, payload)
            else:
                self._pool.submit(self._deliver, hook, delivery_id, payload)
        return delivery_ids

    def _deliver(self, hook: HookConfig, delivery_id: int, payload: dict) -> None:
        """M3 path: one try."""
        status, exit_code, error = self._run(hook, delivery_id, payload)
        self.log.finish(delivery_id, status, exit_code, error)

    def run_delivery(self, hook_name: str, delivery_id: int, final: bool) -> tuple[bool, int | None, str | None]:
        """M4 path (the hook.deliver job): one try; the queue decides about the next one.
        Returns (delivered, exit code, error)."""
        hook = self.find(hook_name)
        payload = self.log.get(delivery_id)["payload"]
        status, exit_code, error = self._run(hook, delivery_id, payload)
        if status != "delivered" and not final:
            status = "retrying"
        self.log.finish(delivery_id, status, exit_code, error)
        return status == "delivered", exit_code, error

    def _run(self, hook: HookConfig, delivery_id: int, payload: dict) -> tuple[str, int | None, str | None]:
        event = payload["event"]
        status, exit_code, error = "failed", None, None
        try:
            with observability.track("hook.deliver", hook=hook.name, hook_event=event) as extra:
                try:
                    result = subprocess.run(
                        hook.command, input=json.dumps(payload, ensure_ascii=False), text=True,
                        encoding="utf-8", capture_output=True, timeout=hook.timeout_seconds,
                        env=script_environment(event, delivery_id), shell=False,
                    )
                    exit_code = result.returncode
                    extra["exit_code"] = exit_code
                    if exit_code == 0:
                        status = "delivered"
                    else:
                        error = redact_text((result.stderr or "").strip()[-500:]) or f"exit code {exit_code}"
                except subprocess.TimeoutExpired:
                    error = f"no answer within {hook.timeout_seconds} s"
                except OSError as exc:                  # command not found, not executable...
                    error = f"could not start: {exc.strerror or exc}"
                extra["delivery_status"] = status
        except Exception:                               # never let a hook crash the service
            logger.exception("hook %s failed unexpectedly", hook.name)
            error = error or "unexpected error"
        if status == "failed":
            logger.warning("hook %s (%s) failed: %s", hook.name, event, error)
        return status, exit_code, error

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=True)
