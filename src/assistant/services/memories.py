"""Memories: what the assistant should keep in mind about the user, across conversations.

Categories used from M5:
  fact               something true about the user ("Diego works on project Alpha")
  preference         how the user likes things done ("prefers short answers") - every assistant sees it
  style:<assistant>  a preference for one assistant only ("style:calendar" - "always give times in 24h")
  scheduling_rule    a rule the calendar must follow ("never schedule anything on Fridays") - enforced
                     by the calendar tools themselves, not left to the model (assistants/rules.py)
"""

import re

from assistant.services.errors import InvalidInput
from assistant.services.records import RecordService

CATEGORY = re.compile(r"^(fact|preference|scheduling_rule|style:[a-z]{1,30})$")


class MemoryService(RecordService):
    kind = "memory"

    def prepare(self, values: dict, current: dict | None) -> dict:
        if "category" in values and not CATEGORY.match(str(values["category"])):
            raise InvalidInput("category: fact, preference, scheduling_rule or style:<assistant>")
        return values

    def active(self, limit: int = 500) -> list[dict]:
        """Every memory not in the trash, pinned first, then newest."""
        items = self.list_items(limit=limit)
        return sorted(items, key=lambda m: (not m["pinned"]), reverse=False)

    def by_category(self, *categories: str) -> list[dict]:
        return [m for m in self.active() if m["category"] in categories]
