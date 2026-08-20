"""
Marshal task dispatch (PRD §11.2, §10.2) — the "redistribute security
personnel" half of PRD §7.4's execution fan-out.

Two doors create a task, and the difference is deliberate:

- **`dispatch()`** — the fan-out from an approved intervention. It knows the
  zone and the instruction but not who is going to do it, so the task lands
  in that zone's queue with `marshal_id` unset. PRD §11.5's entity table
  gives `Task` a `marshal_id`; making it optional is the one deviation here,
  and it is what lets an approval dispatch work before a roster exists rather
  than inventing marshal identities to address it to.
- **`assign()`** — `POST /v1/marshals/{id}/tasks`, a named marshal gets a
  named job. Phase 7's marshal app also claims queued tasks through this.

The lifecycle (`issued -> accepted -> en_route -> on_site -> complete`) is
PRD §10.2's Tasks screen, and it is enforced here rather than in the client:
a marshal's phone is the least trustworthy place to decide what a valid
state transition is.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from app.schemas import Task, TaskStatus, TaskUrgency

# Forward-only. A marshal can abandon a task by leaving it, not by rewinding
# it — an audit trail that can move backwards is not one an inquiry can read.
ORDER: list[TaskStatus] = ["issued", "accepted", "en_route", "on_site", "complete"]


class TaskStore:
    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}

    def reset(self) -> None:
        self._tasks.clear()

    def dispatch(
        self,
        zone_id: str,
        instruction: str,
        reason: str = "",
        urgency: TaskUrgency = "urgent",
        intervention_id: Optional[str] = None,
        marshal_id: Optional[str] = None,
    ) -> Task:
        task = Task(
            marshal_id=marshal_id,
            zone_id=zone_id,
            instruction=instruction,
            reason=reason,
            urgency=urgency,
            intervention_id=intervention_id,
        )
        self._tasks[task.id] = task
        return task

    def assign(self, marshal_id: str, task: Task) -> Task:
        task.marshal_id = marshal_id
        task.updated_at = datetime.now(timezone.utc)
        self._tasks[task.id] = task
        return task

    def get(self, task_id: str) -> Optional[Task]:
        return self._tasks.get(task_id)

    def list(self, marshal_id: Optional[str] = None, zone_id: Optional[str] = None) -> list[Task]:
        tasks = list(self._tasks.values())
        if marshal_id is not None:
            tasks = [t for t in tasks if t.marshal_id == marshal_id]
        if zone_id is not None:
            tasks = [t for t in tasks if t.zone_id == zone_id]
        return sorted(tasks, key=lambda t: t.issued_at, reverse=True)

    def set_status(self, task_id: str, status: TaskStatus) -> Optional[Task]:
        """Advance a task. Returns None for an unknown id; raises for a
        backwards or repeated transition, which is a client bug rather than a
        missing record and should not be answered with a 404."""
        task = self._tasks.get(task_id)
        if task is None:
            return None
        if ORDER.index(status) <= ORDER.index(task.status):
            raise ValueError(f"Task {task_id} is already '{task.status}'; cannot move back to '{status}'")
        task.status = status
        task.updated_at = datetime.now(timezone.utc)
        if status == "complete":
            task.completed_at = task.updated_at
        return task
