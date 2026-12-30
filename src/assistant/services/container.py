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
from assistant.services.memories import MemoryService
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
    # ---- M5 ----
    memories: MemoryService = None
    llm_registry: object = None          # providers -> LangChain chat models (tests register fakes here)
    catalog: object = None               # models, prices, the default model, switch checks
    gateway: object = None               # the ONE way to call a model
    assistants: object = None            # general, personal, calendar, tasks (+ M6: documents, research, tables)
    # ---- M6 ----
    knowledge: object = None             # documents: indexing, retrieval, contradictions, quality score
    # ---- M7 ----
    runs: object = None                  # multi-step runs: start, resume, replay, branch, compare
    meetings: object = None              # analysed meetings, commitments, trends
    # ---- UI M8 ----
    trust: object = None                 # rules, dry run, approvals, audit, alerts, hidden details, export/erase

    def search(self, text: str, kinds=None, limit: int = 20) -> list[dict]:
        return self.store.search(text, kinds=kinds, limit=limit)

    def close(self) -> None:
        if self.jobs is not None:
            self.jobs.stop()
        if self.runs is not None:
            self.runs.close()
        self.hooks.close()


def build_services(settings: Settings, store, background_hooks: bool = True, *, clock=None,
                   settings_provider=None, uploads_dir: Path | None = None, llm_sleep=None,
                   knowledge_models=None) -> Services:
    """background_hooks=True: hook deliveries go through the job queue (retried; `assistant serve`).
    False: delivered at once, in order (tests, demos).
    settings_provider: a function giving the CURRENT settings (live settings); default: these settings.
    clock: where 'now' comes from (tests pass a FakeClock to travel through a weekend).
    llm_sleep: how the gateway waits between retries (tests pass a fake: no real waiting).
    knowledge_models: the embedder and re-ranker (tests pass FakeModels: no torch, no model files)."""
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
    _add_llm(services, settings, settings_provider, llm_sleep)
    from assistant.knowledge.service import KnowledgeService

    services.knowledge = KnowledgeService(services, settings_provider, models=knowledge_models)
    from assistant.workflows.meetings import MeetingService
    from assistant.workflows.runtime import RunService

    services.runs = RunService(services, settings_provider, Path(settings.data_dir) / "runs.db")
    services.meetings = MeetingService(services)
    from assistant.services.trust import TrustService

    services.trust = TrustService(services, settings_provider)
    boundary.on_refused = lambda workspace, relative: services.trust.file_refused(
        "files", f"{workspace}/{relative}")
    boundary.on_read = services.trust.file_read
    jobs.add_dead_listener(dead_job_listener(services))
    return services


def _add_llm(services: Services, settings: Settings, settings_provider, llm_sleep) -> None:
    """M5: the gateway and the assistants (imported here: LangChain loads only when services are built)."""
    import time

    from assistant.assistants.service import AssistantService
    from assistant.llm.catalog import Catalog
    from assistant.llm.gateway import Gateway
    from assistant.llm.providers import ProviderRegistry

    services.memories = MemoryService(services.store)
    services.memories.services = services
    services.memories.settings = settings_provider
    services.llm_registry = ProviderRegistry()
    services.catalog = Catalog(services.store, services.llm_registry, settings_provider)
    services.catalog.sync_gateway()         # [llm_gateway] in config.toml, if any
    services.gateway = Gateway(services.store, services.catalog, services.llm_registry, settings_provider,
                               sleep=llm_sleep or time.sleep)
    services.assistants = AssistantService(services, services.gateway, services.catalog, settings_provider,
                                           prompt_dir=Path(settings.data_dir) / "prompts")
