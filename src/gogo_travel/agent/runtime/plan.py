"""Plan notebook: task plan with status updates pushed to the frontend."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.core.ids import new_id
from gogo_travel.domain.enums import EventType


class PlanStatus(StrEnum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"


@dataclass
class PlanTask:
    id: str
    title: str
    status: PlanStatus = PlanStatus.PENDING


@dataclass
class PlanNotebook:
    session_id: str = ""
    bus: EventBus | None = None
    tasks: list[PlanTask] = field(default_factory=list)

    def add(self, title: str) -> PlanTask:
        task = PlanTask(id=new_id("task_"), title=title)
        self.tasks.append(task)
        return task

    def find(self, task_id: str) -> PlanTask | None:
        return next((t for t in self.tasks if t.id == task_id), None)

    def snapshot(self) -> list[dict[str, Any]]:
        return [{"id": t.id, "title": t.title, "status": t.status.value} for t in self.tasks]

    async def update(self, task_id: str, status: PlanStatus) -> PlanTask | None:
        task = self.find(task_id)
        if task is None:
            return None
        task.status = status
        await self._publish()
        return task

    async def _publish(self) -> None:
        if self.bus is not None and self.session_id:
            await self.bus.publish(EventType.PLAN_UPDATE, self.session_id, {"tasks": self.snapshot()})

    @property
    def completed(self) -> bool:
        return bool(self.tasks) and all(t.status in {PlanStatus.DONE, PlanStatus.FAILED} for t in self.tasks)
