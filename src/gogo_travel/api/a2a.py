"""A2A protocol endpoints: public agent card and authenticated JSON-RPC 2.0 task API."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from gogo_travel import __version__
from gogo_travel.agent.subagents.factory import AgentFactory
from gogo_travel.api.deps import AuthUser, get_current_user
from gogo_travel.application.a2a import A2AError, A2AService
from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(tags=["a2a"])
PROTOCOL_VERSION = "0.3.0"


def build_agent_card(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    base_url = str(request.base_url).rstrip("/")
    skills = [
        {
            "id": agent["name"],
            "name": agent["display_name"],
            "description": agent["description"],
            "tags": ["travel", "agent"],
        }
        for agent in AgentFactory.describe_agents()
    ]
    return {
        "name": settings.app_name,
        "description": "Yichun-Agent 企业差旅多智能体助手：差旅单管理、行程规划与审核、预订执行、政策咨询、报销",
        "url": f"{base_url}/api/a2a",
        "version": __version__,
        "protocolVersion": PROTOCOL_VERSION,
        "capabilities": {"streaming": False, "pushNotifications": False, "stateTransitionHistory": True},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "skills": skills,
    }


@router.get("/.well-known/agent-card.json", include_in_schema=False)
async def agent_card(request: Request) -> dict[str, Any]:
    return build_agent_card(request)


@router.get("/.well-known/agent.json", include_in_schema=False)
async def agent_card_legacy(request: Request) -> dict[str, Any]:
    return build_agent_card(request)


def _rpc_result(request_id: Any, result: Any) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})


def _rpc_error(request_id: Any, code: int, message: str, data: Any = None) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": error})


@router.post("/api/a2a")
async def a2a_rpc(
    payload: dict[str, Any],
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> JSONResponse:
    request_id = payload.get("id")
    if payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
        return _rpc_error(request_id, -32600, "Invalid Request")
    method = payload["method"]
    params = payload.get("params") or {}
    if not isinstance(params, dict):
        return _rpc_error(request_id, -32602, "Invalid params")
    service: A2AService = request.app.state.a2a
    try:
        if method == "message/send":
            task = await service.send_message(request.app.state.chat_service, user.user_id, params)
            return _rpc_result(request_id, task)
        if method == "tasks/get":
            task_id = params.get("id") or params.get("taskId")
            if not isinstance(task_id, str) or not task_id:
                return _rpc_error(request_id, -32602, "Invalid params: id is required")
            return _rpc_result(request_id, service.get_task(task_id))
        return _rpc_error(request_id, -32601, f"Method not found: {method}")
    except A2AError as exc:
        return _rpc_error(request_id, exc.code, exc.message, exc.data)
    except Exception as exc:  # noqa: BLE001
        logger.exception("a2a_rpc_failed", method=method, error=str(exc))
        return _rpc_error(request_id, -32000, "Internal error")
