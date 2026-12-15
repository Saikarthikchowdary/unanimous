"""Tasks: create, change, complete, reopen. Completing or reopening tells local scripts."""

from assistant.domain import TaskStatus
from assistant.services.records import RecordService


class TaskService(RecordService):
    kind = "task"

    def change_event(self, before: dict, after: dict) -> str:
        if after["status"] == TaskStatus.DONE and before["status"] != TaskStatus.DONE:
            return "task.completed"
        if before["status"] == TaskStatus.DONE and after["status"] != TaskStatus.DONE:
            return "task.reopened"
        return "task.updated"

    def complete(self, task_id: str, expected_version, actor: str = "user") -> dict:
        """Mark done. Completing a task that is already done changes nothing (safe to repeat)."""
        return self.update(task_id, {"status": TaskStatus.DONE.value}, expected_version, actor)

    def reopen(self, task_id: str, expected_version, actor: str = "user") -> dict:
        return self.update(task_id, {"status": TaskStatus.TODO.value}, expected_version, actor)
