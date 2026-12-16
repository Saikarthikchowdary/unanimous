"""Kinds of background job, and the rule for each one when work was missed while the app was off.

The table every kind fills in (shown to the user by GET /api/v2/jobs/kinds):

* priority      smaller runs sooner (high 10, normal 50, low 90)
* max_attempts  None = the job_max_attempts setting
* concurrency   at most this many of this kind at once (None = only the overall job_workers limit)
* missed        what happens to SCHEDULED runs that came due while the app was off:
                  run_late - each one still runs, marked late (and how late)
                  merge    - all of them become ONE run that covers the whole missed period
                  drop     - they are skipped (written down as "dropped", with the reason);
                             only a run that is on time is done
                Work that was already in the queue is never lost: it runs when the app starts again.
"""

from dataclasses import dataclass
from typing import Callable

from assistant.storage.jobs import PRIORITIES

RUN_LATE, MERGE, DROP = "run_late", "merge", "drop"
MISSED_RULES = (RUN_LATE, MERGE, DROP)


class PermanentJobError(Exception):
    """Trying again will not help (bad input, a file that is gone, a hook that was removed)."""


class JobCancelled(Exception):
    """The user asked the job to stop. `result` says what was done before it stopped."""

    def __init__(self, result: dict | None = None):
        super().__init__("cancelled by the user")
        self.result = result or {}


@dataclass(frozen=True)
class JobKind:
    name: str
    handler: Callable
    description: str
    priority: int = PRIORITIES["normal"]
    max_attempts: int | None = None
    concurrency: int | None = None
    missed: str = RUN_LATE
    missed_repeating: str | None = None       # a different rule for repeating schedules, if any
    why: str = ""                             # the reason for the missed rule, in plain words

    def __post_init__(self):
        for rule in (self.missed, self.missed_repeating):
            if rule is not None and rule not in MISSED_RULES:
                raise ValueError(f"{self.name}: unknown missed rule {rule!r}")

    def missed_rule(self, repeating: bool) -> str:
        return (self.missed_repeating or self.missed) if repeating else self.missed

    def describe(self) -> dict:
        return {"kind": self.name, "description": self.description, "priority": self.priority,
                "max_attempts": self.max_attempts, "concurrency": self.concurrency,
                "missed_once": self.missed, "missed_repeating": self.missed_repeating or self.missed,
                "why": self.why}


class Registry:
    def __init__(self, kinds=()):
        self._kinds: dict[str, JobKind] = {}
        for kind in kinds:
            self.add(kind)

    def add(self, kind: JobKind) -> None:
        self._kinds[kind.name] = kind

    def get(self, name: str) -> JobKind | None:
        return self._kinds.get(name)

    def __contains__(self, name: str) -> bool:
        return name in self._kinds

    def all(self) -> list[JobKind]:
        return [self._kinds[name] for name in sorted(self._kinds)]
