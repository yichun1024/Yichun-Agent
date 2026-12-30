"""A2A (Agent-to-Agent) task protocol helpers: message parsing and in-memory task store."""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any

from gogo_travel.core.ids import new_id
from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)


class A2AError(Exception):
    """JSON-RPC level failure carrying a standard error code."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def extract_message_text(message: dict[str, Any]) -> str:
    """Collect text parts from an A2A message (supports ``kind`` and legacy ``type`` fields)."""
    texts: list[str] = []
    for part in message.get("parts") or []:
        if not isinstance(part, dict):
            continue
        kind = part.get("kind") or part.get("type")
        if kind in {"text", "text/plain"} or (kind is None and "text" in part):
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                texts.append(text.strip())
    return "\n".join(texts).strip()


def _text_part(text: str) -> dict[str, Any]:
    return {"kind": "text", "text": text}


class A2AService:
    """Executes A2A messages against ChatService and keeps recent task snapshots for tasks/get."""

    def __init__(self, *, max_tasks: int = 1000) -> None:
        self._tasks: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._max_tasks = max(1, max_tasks)

    def _store(self, task: dict[str, Any]) -> None:
        self._tasks[task["id"]] = task
        self._tasks.move_to_end(task["id"])
        while len(self._tasks) > self._max_tasks:
            self._tasks.popitem(last=False)

    def count(self) -> int:
        return len(self._tasks)

    def get_task(self, task_id: str) -> dict[str, Any]:
        task = self._tasks.get(task_id)
        if task is None:
            raise A2AError(-32001, "Task not found", {"taskId": task_id})
        return task

    async def send_message(self, chat_service: Any, user_id: str, params: dict[str, Any]) -> dict[str, Any]:
        message = params.get("message")
        if not isinstance(message, dict):
            raise A2AError(-32602, "Invalid params: message is required")
        text = extract_message_text(message)
        if not text:
            raise A2AError(-32602, "Invalid params: message text part is required")
        session_id = str(params.get("contextId") or message.get("contextId") or new_id("ctx_"))
        task_id = new_id("task_")
        try:
            result = await chat_service.handle(session_id, user_id, text)
        except Exception as exc:  # noqa: BLE001
            logger.warning("a2a_task_failed", task_id=task_id, error=str(exc))
            task = {
                "id": task_id,
                "contextId": session_id,
                "status": {
                    "state": "failed",
                    "timestamp": time.time(),
                    "message": {"role": "agent", "parts": [_text_part(f"任务执行失败: {exc}")]},
                },
                "history": [message],
                "metadata": {"error": str(exc)},
            }
            self._store(task)
            return task

        agent_message = {"role": "agent", "messageId": result.message_id, "parts": [_text_part(result.text)]}
        task = {
            "id": task_id,
            "contextId": session_id,
            "status": {"state": "completed", "timestamp": time.time()},
            "artifacts": [{"artifactId": f"art_{task_id}", "name": "response", "parts": [_text_part(result.text)]}],
            "history": [message, agent_message],
            "metadata": {
                "agent": result.agent,
                "reason": result.reason,
                "intent": result.intent,
                "title": result.title,
            },
        }
        self._store(task)
        return task
