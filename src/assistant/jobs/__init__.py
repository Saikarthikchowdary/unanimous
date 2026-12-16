"""M4 background work: a job queue in SQLite, workers with a limit, a scheduler for one-off and
repeating work, and a rule per job kind for work missed while the app was off.

    kinds.py      what a kind of job is (priority, attempts, concurrency, missed-work rule)
    handlers.py   the kinds this project has, and what each one does
    worker.py     the work limiter and the threads that run jobs
    scheduler.py  turns schedules (reminders, briefing, maintenance) into jobs at the right time
    system.py     JobSystem: the one object the rest of the project talks to
    context.py    what a running job can use (progress, cancel check, checkpoint)
"""

from assistant.jobs.kinds import DROP, MERGE, RUN_LATE, JobCancelled, JobKind, PermanentJobError, Registry
from assistant.jobs.system import JobSystem

__all__ = ["DROP", "MERGE", "RUN_LATE", "JobCancelled", "JobKind", "JobSystem", "PermanentJobError", "Registry"]
