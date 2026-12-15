"""Notes: create, edit, search, history and restore (the M2 rules, offered as a service)."""

from assistant.services.records import RecordService


class NoteService(RecordService):
    kind = "note"

    def search(self, text: str, limit: int = 20) -> list[dict]:
        return self.store.search(text, kinds=["note"], limit=limit)
