"""Build the whole service layer once, from settings and the data store.

The API, the CLI and (from M5) the agents all receive this one object, so they share the same
rules, the same boundary and the same hooks.
"""

from dataclasses import dataclass

from assistant.boundary import Boundary
from assistant.hooks import HookDispatcher
from assistant.services.calendar import CalendarService
from assistant.services.files import FileService
from assistant.services.notes import NoteService
from assistant.services.tasks import TaskService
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

    def search(self, text: str, kinds=None, limit: int = 20) -> list[dict]:
        return self.store.search(text, kinds=kinds, limit=limit)

    def close(self) -> None:
        self.hooks.close()


def build_services(settings: Settings, store, background_hooks: bool = True) -> Services:
    hooks = HookDispatcher(settings.hooks, store.hook_log, background=background_hooks)
    boundary = Boundary(settings.workspaces)
    return Services(
        store=store, hooks=hooks, boundary=boundary,
        tasks=TaskService(store, hooks.notify),
        calendar=CalendarService(store, hooks.notify),
        notes=NoteService(store, hooks.notify),
        files=FileService(boundary),
    )
