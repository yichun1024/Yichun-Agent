"""Chat application service: session history, intent pipeline, dispatch and persistence."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gogo_travel.agent.pipeline import AgentPipeline, RouteDecision
from gogo_travel.agent.runtime.events import Event, EventBus
from gogo_travel.agent.runtime.hooks import HookContext
from gogo_travel.agent.runtime.message import Msg
from gogo_travel.agent.runtime.registry import ExecutionRegistry
from gogo_travel.agent.runtime.session import SessionManager
from gogo_travel.agent.subagents.base import SUBAGENT_SPECS
from gogo_travel.agent.subagents.factory import AgentFactory
from gogo_travel.agent.tools.deps import ToolDeps
from gogo_travel.application.insights import DEFAULT_TITLE, ConversationInsights, derive_title
from gogo_travel.application.memory import MemoryService
from gogo_travel.core.errors import AppError
from gogo_travel.core.logging import get_logger
from gogo_travel.core.settings import Settings
from gogo_travel.domain.enums import EventType
from gogo_travel.domain.ports import LLMClient
from gogo_travel.infrastructure.chat_repositories import (
    ConversationRepository,
    MessageRepository,
    SessionRepository,
)
from gogo_travel.infrastructure.db import Database

logger = get_logger(__name__)


@dataclass
class ChatResult:
    session_id: str
    text: str
    agent: str = "master"
    reason: str = ""
    intent: dict[str, Any] = field(default_factory=dict)
    message_id: str = ""
    title: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "text": self.text,
            "agent": self.agent,
            "reason": self.reason,
            "intent": self.intent,
            "message_id": self.message_id,
            "title": self.title,
        }


class ChatService:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        llm: LLMClient,
        pipeline: AgentPipeline,
        bus: EventBus,
        storage: Any | None = None,
        executions: ExecutionRegistry | None = None,
        factory: AgentFactory | None = None,
        extra_tool_registrars: dict[str, Any] | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.llm = llm
        self.pipeline = pipeline
        self.bus = bus
        self.storage = storage
        self.executions = executions or ExecutionRegistry()
        self.factory = factory or AgentFactory(
            settings=settings, llm=llm, bus=bus, extra_tool_registrars=extra_tool_registrars
        )
        self.insights = ConversationInsights(llm=llm, settings=settings)

    async def handle(self, session_id: str, user_id: str, message: str) -> ChatResult:
        async with self.db.session() as session:
            conversations = ConversationRepository(session)
            messages = MessageRepository(session)
            conversation = await conversations.ensure(session_id, user_id)
            user_message_id = await messages.add(conversation_id=session_id, role="user", content=message)

            session_mgr = SessionManager(repo=SessionRepository(session), max_messages=40)
            state = await session_mgr.get(session_id)
            is_first_turn = conversation.title == DEFAULT_TITLE and not state.messages
            title = conversation.title
            history = list(state.messages)
            history_text = "\n".join(
                f"{'用户' if m.role == 'user' else '助手'}: {m.content}" for m in history[-6:] if m.content
            )

            decision = await self.pipeline.decide(message, history_text=history_text)
            memory_text = ""
            if self.settings.longterm_memory_enabled:
                memory_text = await MemoryService(session).recall_text(
                    user_id, limit=self.settings.longterm_memory_prompt_limit
                )
            deps = ToolDeps(
                session=session,
                user_id=user_id,
                settings=self.settings,
                storage=self.storage,
                bus=self.bus,
                memory_text=memory_text,
            )
            ctx = HookContext(session_id=session_id, user_id=user_id, agent_name="master")
            if self.executions.cancel_event(session_id) is not None:
                ctx.cancel_event = self.executions.cancel_event(session_id)  # type: ignore[assignment]

            text, agent_name = await self._dispatch(decision, message, history, ctx, deps, session_id)

            pending = ctx.state.get("pending") if isinstance(ctx.state, dict) else None
            if pending:
                state.pending = pending
            assistant_text = text or ("等待你补充信息…" if pending else "（无回复内容）")
            state.messages = [
                *history,
                Msg("user", message),
                Msg("assistant", assistant_text, meta={"agent": agent_name}),
            ]
            state.active_agent = agent_name
            await session_mgr.save(state)

            assistant_message_id = await messages.add(
                conversation_id=session_id,
                role="agent",
                content=assistant_text,
                agent_name=agent_name,
                extra={
                    "intent": decision.intent.model_dump(mode="json"),
                    "reason": decision.reason,
                    "rewritten": decision.rewritten,
                    "pending_interaction": pending,
                    "user_message_id": user_message_id,
                },
            )
            await conversations.touch(session_id)
            if self.settings.longterm_memory_enabled:
                await MemoryService(session).remember_from_text(user_id, message)
            if is_first_turn and title == DEFAULT_TITLE:
                title = derive_title(message)
                await conversations.rename(session_id, user_id, title)

            result = ChatResult(
                session_id=session_id,
                text=assistant_text,
                agent=agent_name,
                reason=decision.reason,
                intent=decision.intent.model_dump(mode="json"),
                message_id=assistant_message_id,
                title=title,
            )
            await self.bus.publish(
                EventType.DONE,
                session_id,
                {
                    "message_id": assistant_message_id,
                    "agent": agent_name,
                    "reason": decision.reason,
                    "title": title,
                },
            )
            return result

    async def _dispatch(
        self,
        decision: RouteDecision,
        message: str,
        history: list[Msg],
        ctx: HookContext,
        deps: ToolDeps,
        session_id: str,
    ) -> tuple[str, str]:
        if decision.direct and decision.target_agent is not None:
            agent_name = decision.target_agent.value
            agent = self.factory.build(agent_name, deps=deps, session_id=session_id)
            ctx.agent_name = agent_name
            result = await agent.run(message, history=history, ctx=ctx)
            return result.text, agent_name

        plan = [item for item in decision.plan if item.target_agent is not None]
        if len(plan) > 1:
            texts: list[str] = []
            last_agent = "master"
            for item in plan:
                agent_name = item.target_agent.value  # type: ignore[union-attr]
                if agent_name not in SUBAGENT_SPECS:
                    continue
                sub_ctx = HookContext(
                    session_id=session_id,
                    user_id=deps.user_id,
                    agent_name=agent_name,
                    state=ctx.state,
                    cancel_event=ctx.cancel_event,
                )
                agent = self.factory.build(agent_name, deps=deps, session_id=session_id)
                result = await agent.run(message, ctx=sub_ctx, emit_message=False)
                last_agent = agent_name
                if result.text:
                    texts.append(f"【{SUBAGENT_SPECS[agent_name].display_name}】{result.text}")
            if texts:
                combined = "\n\n".join(texts)
                await self.bus.publish(EventType.MESSAGE, session_id, {"content": combined, "agent": last_agent})
                return combined, last_agent

        agent = self.factory.build("master", deps=deps, session_id=session_id)
        ctx.agent_name = "master"
        result = await agent.run(message, history=history, ctx=ctx)
        return result.text, "master"

    async def regenerate_title(self, session_id: str, user_id: str) -> str:
        async with self.db.session() as session:
            conversations = ConversationRepository(session)
            conversation = await conversations.get(session_id, user_id)
            if conversation is None:
                raise AppError.not_found("会话不存在")
            first_message = await MessageRepository(session).first_user_content(session_id)
            if not first_message:
                raise AppError.bad_request("会话还没有用户消息，无法生成标题")
            title = await self.insights.generate_title(first_message)
            await conversations.rename(session_id, user_id, title)
            return title

    async def suggestions(self, session_id: str, user_id: str) -> list[str]:
        async with self.db.session() as session:
            conversation = await ConversationRepository(session).get(session_id, user_id)
            if conversation is None:
                raise AppError.not_found("会话不存在")
            messages = await MessageRepository(session).list_by_conversation(session_id, limit=20)
        last_message = ""
        last_agent = "master"
        for item in reversed(messages):
            if item.get("content"):
                last_message = str(item["content"])
                last_agent = str(item.get("agent_name") or "master")
                break
        context = "\n".join(
            f"{'用户' if m['role'] == 'user' else '助手'}: {m['content']}" for m in messages[-6:] if m.get("content")
        )
        items = await self.insights.generate_suggestions(
            last_message=last_message, agent=last_agent, recent_context=context
        )
        await self.bus.publish(EventType.SUGGESTIONS, session_id, {"suggestions": items})
        return items

    async def interrupt(self, session_id: str) -> bool:
        interrupted = await self.executions.interrupt(session_id)
        if interrupted:
            await self.bus.publish(EventType.INTERRUPTED, session_id, {"agent": "system"})
        return interrupted

    async def respond(self, session_id: str, user_id: str, interaction_id: str, answer: Any) -> ChatResult:
        async with self.db.session() as session:
            state = await SessionManager(repo=SessionRepository(session), max_messages=40).get(session_id)
            pending = state.pending or {}
        question = pending.get("question", "")
        state.pending = None
        answer_text = f"（针对问题「{question}」的回答）{answer}" if question else str(answer)
        return await self.handle(session_id, user_id, answer_text)

    async def emit_error(self, session_id: str, message: str = "处理失败，请稍后重试") -> Event:
        return await self.bus.publish(EventType.MESSAGE, session_id, {"content": message, "agent": "system"})
