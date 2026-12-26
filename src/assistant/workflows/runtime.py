"""Runs of the multi-step assistants.

* A run is a row in wf_runs (what was asked, status, result, problems) AND an M4 job
  (`workflow.run`): the job queue gives retries with back-off, a lease that a restarted app takes
  over, cancelling, and the live feed.
* The steps are a LangGraph graph with a SQLite checkpointer (data/runs.db). After every step the
  state is saved, so a run that was interrupted (the app stopped, a temporary failure) continues
  from the last finished step instead of starting again.
* Every checkpoint is tagged with the run that wrote it (metadata run_id). The thread is the
  original run's id; replays and branches of it write into the same thread under their own run id.
    resume   continue the same run from its latest checkpoint
    replay   a NEW run that starts again from any checkpoint of an earlier run (same state)
    branch   a NEW run from a checkpoint, with some of the state changed first
    compare  two runs side by side
  Replays and branches are previews (apply=false): they do not create tasks or meetings unless the
  user asks for apply=true. Even then nothing is created twice (stable ids, see meetings.py).
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphRecursionError

from assistant import observability
from assistant.domain import new_id, utc_now
from assistant.jobs.kinds import JobCancelled, PermanentJobError
from assistant.services.errors import Conflict, InvalidInput, NotFound
from assistant.storage.errors import NotFoundError
from assistant.storage.workflows import FINISHED
from assistant.workflows.common import Deps, RunCancelled, StepError, normalize

logger = logging.getLogger(__name__)

RECURSION_LIMIT = 80


class WorkflowError(Exception):
    """A bug or an unexpected failure inside a step (not a model failure)."""


def _workflows() -> dict:
    from assistant.workflows import email, meetings, presentations

    return {w.kind: w for w in (meetings.WORKFLOW, presentations.WORKFLOW, email.WORKFLOW)}


class RunService:
    def __init__(self, services, settings_provider, checkpoint_path: Path):
        self.services = services
        self.store = services.store
        self.settings = settings_provider
        self.checkpoint_path = Path(checkpoint_path)
        self._saver = None
        self._lock = threading.Lock()
        self.workflows = _workflows()

    # ---------------- the checkpointer ----------------

    @property
    def saver(self) -> SqliteSaver:
        with self._lock:
            if self._saver is None:
                self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
                connection = sqlite3.connect(str(self.checkpoint_path), check_same_thread=False)
                connection.execute("PRAGMA journal_mode=WAL")
                self._saver = SqliteSaver(connection)
                self._saver.setup()
            return self._saver

    def close(self) -> None:
        with self._lock:
            if self._saver is not None:
                self._saver.conn.close()
                self._saver = None

    def _workflow(self, kind: str):
        if kind not in self.workflows:
            raise InvalidInput(f"unknown kind of run {kind!r}; there are: {', '.join(self.workflows)}")
        return self.workflows[kind]

    def _app(self, run: dict, deps: Deps | None = None):
        workflow = self._workflow(run["kind"])
        deps = deps or Deps(self.services, run, self.settings())
        return workflow.build(deps).compile(checkpointer=self.saver)

    @staticmethod
    def _config(thread_id: str, run_id: str, checkpoint_id: str | None = None) -> dict:
        configurable = {"thread_id": thread_id, "checkpoint_ns": ""}
        if checkpoint_id:
            configurable["checkpoint_id"] = checkpoint_id
        return {"configurable": configurable, "metadata": {"run_id": run_id}, "recursion_limit": RECURSION_LIMIT}

    def _latest_checkpoint(self, run: dict) -> str | None:
        for item in self.saver.list({"configurable": {"thread_id": run["thread_id"]}},
                                    filter={"run_id": run["id"]}, limit=1):
            return item.config["configurable"]["checkpoint_id"]
        return None

    def _checkpoint_exists(self, run: dict, checkpoint_id: str) -> bool:
        found = self.saver.get_tuple({"configurable": {"thread_id": run["thread_id"], "checkpoint_ns": "",
                                                       "checkpoint_id": checkpoint_id}})
        return found is not None

    # ---------------- starting ----------------

    def start(self, kind: str, values: dict, *, apply: bool = True, label: str = "", model: str | None = None) -> dict:
        workflow = self._workflow(kind)
        prepared = workflow.prepare(self.services, dict(values or {}))     # bad input fails here, at once
        if model is not None and self.store.llm.model(model) is None:
            raise InvalidInput(f"unknown model {model!r}")
        run = self.store.runs.add({"kind": kind, "status": "queued", "mode": "new", "apply": apply,
                                   "label": label[:200], "variant": {"model": model} if model else {},
                                   "input": prepared})
        return self._queue(run, "started")

    def _queue(self, run: dict, why: str) -> dict:
        attempt = (run.get("progress") or {}).get("queued_times", 0) + 1
        job, _ = self.services.jobs.enqueue("workflow.run", {"run_id": run["id"]},
                                            dedupe_key=f"run:{run['id']}:{attempt}",
                                            note=f"{run['kind']} run {run['id']}")
        progress = {**(run.get("progress") or {}), "queued_times": attempt}
        run = self.store.runs.update(run["id"], job_id=job["id"], status="queued", progress=progress)
        self.services.hub.publish("run", run["id"], "queued", {"kind": run["kind"], "why": why, "job_id": job["id"]})
        observability.record("run.queued", run_id=run["id"], kind=run["kind"], why=why, job_id=job["id"])
        return run

    def replay(self, run_id: str, checkpoint_id: str | None = None, *, apply: bool = False, label: str = "",
               model: str | None = None) -> dict:
        return self._fork(run_id, checkpoint_id, None, apply, label, model)

    def branch(self, run_id: str, checkpoint_id: str, changes: dict, *, apply: bool = False, label: str = "",
               model: str | None = None) -> dict:
        if not changes:
            raise InvalidInput("a branch needs changes: the state values to change at that step")
        return self._fork(run_id, checkpoint_id, changes, apply, label, model)

    def _fork(self, run_id: str, checkpoint_id: str | None, changes: dict | None, apply: bool, label: str,
              model: str | None = None) -> dict:
        origin = self.get(run_id)
        if model is not None and self.store.llm.model(model) is None:
            raise InvalidInput(f"unknown model {model!r}")
        # UI M7 (gap U-B14): a replay can use another model - "replay it with a different setting"
        variant = {**(origin.get("variant") or {}), "model": model} if model else (origin.get("variant") or {})
        if checkpoint_id is None:                       # replay from the very first step
            steps = self.steps(run_id)
            if not steps:
                raise Conflict(f"run {run_id} has no steps yet to replay from")
            checkpoint_id = steps[0]["checkpoint_id"]
        if not self._checkpoint_exists(origin, checkpoint_id):
            raise NotFound(f"no step {checkpoint_id} in run {run_id}", kind="checkpoint", id=checkpoint_id)
        if changes:
            known = self.state(run_id, checkpoint_id)["values"]
            unknown = sorted(set(changes) - set(known))
            if unknown:
                raise InvalidInput(f"these are not part of the state at that step: {', '.join(unknown)}; "
                                   f"it has: {', '.join(sorted(known))}")
        run = self.store.runs.add({
            "kind": origin["kind"], "status": "queued", "mode": "branch" if changes else "replay",
            "thread_id": origin["thread_id"], "parent_run_id": origin["id"], "from_checkpoint_id": checkpoint_id,
            "apply": apply, "label": label[:200] or f"{'branch' if changes else 'replay'} of {origin['id']}",
            "variant": variant, "input": origin["input"], "changes": changes or {}})
        return self._queue(run, "branched" if changes else "replayed")

    def resume(self, run_id: str) -> dict:
        run = self.get(run_id)
        if run["status"] in ("succeeded", "partial"):
            raise Conflict(f"run {run_id} has already finished ({run['status']}); replay it to run it again")
        if run["status"] in ("queued", "running", "retrying"):
            raise Conflict(f"run {run_id} is already {run['status']}")
        return self._queue(run, "resumed")

    def cancel(self, run_id: str) -> dict:
        run = self.get(run_id)
        if run["status"] in FINISHED:
            return run
        if run.get("job_id"):
            job = self.services.jobs.cancel(run["job_id"])
            if job["status"] == "running":
                self.services.hub.publish("run", run_id, "cancel_requested", {})
                return self.store.runs.update(run_id, status="cancelling")
        run = self.store.runs.update(run_id, status="cancelled", finished_at=utc_now(), error="cancelled by the user")
        self.services.hub.publish("run", run_id, "cancelled", {})
        return run

    # ---------------- running (the job handler) ----------------

    def execute(self, ctx) -> dict:
        run_id = ctx.payload["run_id"]
        try:
            run = self.store.runs.get(run_id)
        except NotFoundError:
            raise PermanentJobError(f"run {run_id} no longer exists") from None
        if run["status"] in FINISHED:
            return {"run_id": run_id, "status": run["status"], "already_finished": True}
        hub = self.services.hub
        progress = dict(run.get("progress") or {})
        progress.setdefault("steps", [])
        progress["attempt"] = ctx.attempt
        run = self.store.runs.update(run_id, status="running", job_id=ctx.id, error=None, error_kind=None,
                                     started_at=run.get("started_at") or utc_now(), progress=progress)
        deps = Deps(self.services, run, self.settings())
        app = self._app(run, deps)
        latest = self._latest_checkpoint(run)
        hub.publish("run", run_id, "running", {"kind": run["kind"], "attempt": ctx.attempt,
                                               "continuing_from": latest})
        observability.record("run.started", run_id=run_id, kind=run["kind"], attempt=ctx.attempt,
                             resumed=latest is not None, mode=run["mode"])

        if latest is not None:                          # an earlier attempt got this far: continue from there
            config, start = self._config(run["thread_id"], run_id, latest), None
            if not app.get_state(config).next:          # it had finished; only the bookkeeping was lost
                return self._finish(run, app, deps, progress)
        elif run["mode"] == "new":
            config = self._config(run["thread_id"], run_id)
            start = self._workflow(run["kind"]).initial_state(run["input"])
        elif run["mode"] == "replay":
            config, start = self._config(run["thread_id"], run_id, run["from_checkpoint_id"]), None
        else:                                           # branch: change the state, then go on from there
            config = app.update_state(self._config(run["thread_id"], run_id, run["from_checkpoint_id"]),
                                      run["changes"])
            config = {**config, "metadata": {"run_id": run_id}, "recursion_limit": RECURSION_LIMIT}
            start = None

        try:
            modes = ["updates", "custom", "checkpoints"]
            for mode, chunk in app.stream(start, config, stream_mode=modes, durability="sync"):
                if mode == "updates":
                    for node in chunk or {}:
                        progress["steps"].append(node)
                        hub.publish("run", run_id, "step", {"step": node, "done": len(progress["steps"])})
                        ctx.progress(len(progress["steps"]), None, f"finished step {node}", force=True)
                    self.store.runs.update(run_id, progress=progress)
                elif mode == "custom":
                    hub.publish("run", run_id, "progress", chunk if isinstance(chunk, dict) else {"message": str(chunk)})
                else:                                   # a checkpoint was saved: a safe moment to stop
                    ctx.stop_if_cancelled({"run_id": run_id})
        except (JobCancelled, RunCancelled):
            self.store.runs.update(run_id, status="cancelled", finished_at=utc_now(), progress=progress,
                                   error="cancelled by the user; resume it to continue from the last step")
            hub.publish("run", run_id, "cancelled", {"steps": len(progress["steps"])})
            raise JobCancelled({"run_id": run_id, "steps": len(progress["steps"])}) from None
        except StepError as exc:
            self._record_calls(run_id, deps, progress)
            return self._failed(run_id, ctx, exc.message, exc.kind, temporary=exc.temporary)
        except GraphRecursionError:
            return self._failed(run_id, ctx, "the run took too many steps (a loop that did not end)", "bug",
                                temporary=False)
        except (PermanentJobError, JobCancelled):
            raise
        except Exception as exc:                         # noqa: BLE001 - a bug: recorded, retried by the job
            logger.exception("run %s failed in a step", run_id)
            return self._failed(run_id, ctx, f"{type(exc).__name__}: {exc}"[:500], "bug", temporary=True)
        return self._finish(run, app, deps, progress)

    def _record_calls(self, run_id: str, deps: Deps, progress: dict) -> None:
        progress["model_calls"] = progress.get("model_calls", 0) + len(deps.calls)
        self.store.runs.update(run_id, progress=progress)

    def _failed(self, run_id: str, ctx, message: str, kind: str, *, temporary: bool):
        last = ctx.attempt >= ctx.max_attempts
        status = "retrying" if temporary and not last else "failed"
        hint = ("it will be tried again automatically and continue from the last finished step" if status == "retrying"
                else "fix the cause, then resume it: it continues from the last finished step")
        self.store.runs.update(run_id, status=status, error=f"{message} ({hint})", error_kind=kind,
                               finished_at=utc_now() if status == "failed" else None)
        self.services.hub.publish("run", run_id, status, {"error": message, "kind": kind, "temporary": temporary})
        observability.record("run.failed" if status == "failed" else "run.retrying", "error",
                             run_id=run_id, kind=kind, temporary=temporary, attempt=ctx.attempt)
        if temporary:
            raise WorkflowError(message)                 # the job queue tries again later (back-off)
        raise PermanentJobError(message)

    def _finish(self, run: dict, app, deps: Deps, progress: dict) -> dict:
        workflow = self._workflow(run["kind"])
        latest = self._latest_checkpoint(run)
        values = app.get_state(self._config(run["thread_id"], run["id"], latest)).values
        output = workflow.output(values)
        issues = list(values.get("issues") or [])
        status = "partial" if values.get("partial") else "succeeded"
        progress["model_calls"] = progress.get("model_calls", 0) + len(deps.calls)
        progress["cost_usd"] = self._cost(run["id"], deps, progress)
        self.store.runs.update(run["id"], status=status, output=output, issues=issues, progress=progress,
                               finished_at=utc_now(), error=None, error_kind=None)
        self.services.hub.publish("run", run["id"], "finished", {"status": status, "issues": len(issues)})
        observability.record("run.finished", run_id=run["id"], kind=run["kind"], status=status,
                             issues=len(issues), model_calls=progress["model_calls"])
        return {"run_id": run["id"], "status": status, "issues": len(issues)}

    def _cost(self, run_id: str, deps: Deps, progress: dict) -> str:
        from decimal import Decimal

        total = Decimal(progress.get("cost_usd") or "0")
        for call in deps.calls:
            try:
                total += Decimal(self.store.llm.request(call["request_id"])["cost_usd"] or "0")
            except Exception:                            # noqa: BLE001 - cost is informative only
                pass
        return f"{total:.6f}"

    # ---------------- examining ----------------

    def get(self, run_id: str) -> dict:
        try:
            return self.store.runs.get(run_id)
        except NotFoundError:
            raise NotFound(f"no run {run_id}", kind="run", id=run_id) from None

    def list(self, kind: str | None = None, status: str | None = None, limit: int = 50) -> list[dict]:
        return self.store.runs.list(kind=kind, status=status, limit=limit)

    def steps(self, run_id: str) -> list[dict]:
        """Every checkpoint of the run, oldest first: which step had just finished, what comes next."""
        run = self.get(run_id)
        app = self._app(run)
        snapshots = list(app.get_state_history({"configurable": {"thread_id": run["thread_id"]}},
                                               filter={"run_id": run_id}))
        snapshots.reverse()
        steps, previous_next = [], ()
        for number, snap in enumerate(snapshots):
            meta = snap.metadata or {}
            finished = list(previous_next) if number else (["(branch: state changed)"] if meta.get("source") == "update"
                                                           else ["(start)"])
            if meta.get("source") == "update":
                finished = ["(state changed by the user)"]
            step = {"number": number, "checkpoint_id": snap.config["configurable"]["checkpoint_id"],
                    "after": finished, "next": list(snap.next), "created_at": snap.created_at,
                    "source": meta.get("source"), "keys": sorted(snap.values or {})}
            if len(finished) > 1 and (snap.values or {}).get("parts"):
                # UI M7 (gap U-B15): steps that ran side by side say which parts worked and which failed
                step["parts"] = [{"index": p.get("index"), "ok": bool(p.get("ok")), "error": p.get("error"),
                                  "kind": p.get("kind"), "attempts": p.get("attempts", 1)}
                                 for p in snap.values["parts"][-len(finished):]]
            steps.append(step)
            previous_next = snap.next
        return steps

    def state(self, run_id: str, checkpoint_id: str | None = None) -> dict:
        run = self.get(run_id)
        app = self._app(run)
        checkpoint_id = checkpoint_id or self._latest_checkpoint(run)
        if checkpoint_id is None:
            raise NotFound(f"run {run_id} has no saved state yet", kind="checkpoint", id=run_id)
        if not self._checkpoint_exists(run, checkpoint_id):
            raise NotFound(f"no step {checkpoint_id} in run {run_id}", kind="checkpoint", id=checkpoint_id)
        snap = app.get_state(self._config(run["thread_id"], run_id, checkpoint_id))
        return {"run_id": run_id, "checkpoint_id": checkpoint_id, "next": list(snap.next), "values": snap.values}

    def compare(self, first_id: str, second_id: str) -> dict:
        """Two runs side by side: status, cost, problems, and per part of the result what is only in
        one of them and what both have."""
        first, second = self.get(first_id), self.get(second_id)
        if first["kind"] != second["kind"]:
            raise InvalidInput(f"runs of different kinds ({first['kind']}, {second['kind']}) cannot be compared")
        workflow = self._workflow(first["kind"])
        view_a = workflow.compare_view(first.get("output") or {})
        view_b = workflow.compare_view(second.get("output") or {})
        sections = {}
        for name in dict.fromkeys([*view_a, *view_b]):
            a_items, b_items = view_a.get(name, []), view_b.get(name, [])
            b_left = list(b_items)
            both, only_a = [], []
            for item in a_items:
                match = next((b for b in b_left if normalize(b) == normalize(item)), None)
                if match is None:
                    only_a.append(item)
                else:
                    both.append(item)
                    b_left.remove(match)
            sections[name] = {"both": both, "only_first": only_a, "only_second": b_left,
                              "same": not only_a and not b_left}

        def side(run: dict) -> dict:
            progress = run.get("progress") or {}
            return {"id": run["id"], "label": run["label"], "mode": run["mode"], "status": run["status"],
                    "variant": run.get("variant"), "from_checkpoint_id": run.get("from_checkpoint_id"),
                    "changes": run.get("changes"), "issues": run.get("issues") or [],
                    "model_calls": progress.get("model_calls"), "cost_usd": progress.get("cost_usd"),
                    "steps": len(progress.get("steps") or [])}

        return {"kind": first["kind"], "first": side(first), "second": side(second), "sections": sections,
                "identical": all(s["same"] for s in sections.values())}

    def artifact(self, run_id: str) -> Path:
        run = self.get(run_id)
        path = (run.get("output") or {}).get("artifact")
        if not path:
            raise NotFound(f"run {run_id} made no file", kind="artifact", id=run_id)
        target = Path(self.settings().data_dir) / path
        if not target.is_file():
            raise NotFound(f"the file of run {run_id} is gone ({path})", kind="artifact", id=run_id)
        return target


def new_run_id() -> str:
    return new_id()
