"""Build the whole service layer once, from settings and the data store.

The API, the CLI and (from M5) the agents all receive this one object, so they share the same
rules, the same boundary, the same hooks - and (M4) the same job queue, progress feed and cache.
"""

from dataclasses import dataclass
from pathlib import Path

from assistant.boundary import Boundary
from assistant.cache import ResultCache
from assistant.clock import SystemClock
from assistant.hooks import HookDispatcher
from assistant.jobs.handlers import build_registry, dead_job_listener
from assistant.jobs.system import JobSystem
from assistant.progress import ProgressHub
from assistant.services.briefing import BriefingService
from assistant.services.calendar import CalendarService
from assistant.services.files import FileService
from assistant.services.notes import NoteService
from assistant.services.schedules import ScheduleService
from assistant.services.tasks import TaskService
from assistant.services.uploads import UploadService
from assistant.settings import Settings


@dataclass
class Services:
    store: object
    hooks: HookDispatcher
    boundary: Boundary
    tasks: TaskService
    calendar: CalendarService
    notes: NoteService
    files: FileService
    # ---- M4 ----
    clock: object = None
    hub: ProgressHub = None
    cache: ResultCache = None
    jobs: JobSystem = None
    schedules: ScheduleService = None
    briefing: BriefingService = None
    uploads: UploadService = None

    def search(self, text: str, kinds=None, limit: int = 20) -> list[dict]:
        return self.store.search(text, kinds=kinds, limit=limit)

    def close(self) -> None:
        if self.jobs is not None:
            self.jobs.stop()
        self.hooks.close()


def build_services(settings: Settings, store, background_hooks: bool = True, *, clock=None,
                   settings_provider=None, uploads_dir: Path | None = None) -> Services:
    """background_hooks=True: hook deliveries go through the job queue (retried; `assistant serve`).
    False: delivered at once, in order (tests, demos).
    settings_provider: a function giving the CURRENT settings (live settings); default: these settings.
    clock: where 'now' comes from (tests pass a FakeClock to travel through a weekend)."""
    settings_provider = settings_provider or (lambda: settings)
    clock = clock or SystemClock()
    hub = ProgressHub()
    cache = ResultCache()
    jobs = JobSystem(store, build_registry(), settings_provider, clock, hub)

    def queue_delivery(delivery_id: int, hook_name: str) -> None:
        jobs.enqueue("hook.deliver", {"delivery_id": delivery_id, "hook": hook_name},
                     dedupe_key=f"hook:{delivery_id}")

    hooks = HookDispatcher(settings.hooks, store.hook_log, background=False,
                           enqueue=queue_delivery if background_hooks else None)
    boundary = Boundary(settings.workspaces)
    calendar = CalendarService(store, hooks.notify)
    calendar.cache = cache
    services = Services(
        store=store, hooks=hooks, boundary=boundary,
        tasks=TaskService(store, hooks.notify),
        calendar=calendar,
        notes=NoteService(store, hooks.notify),
        files=FileService(boundary),
        clock=clock, hub=hub, cache=cache, jobs=jobs,
        schedules=ScheduleService(store, jobs, clock, settings_provider),
        briefing=BriefingService(store, calendar, cache, settings_provider),
        uploads=UploadService(store, boundary, jobs, clock, settings_provider,
                              uploads_dir or Path(settings.data_dir) / "uploads"),
    )
    jobs.services = services
    jobs.add_dead_listener(dead_job_listener(services))
    return services
