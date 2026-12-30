"""Agent factory: assembles toolkit, prompt, hooks and ReAct runtime for each agent."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from gogo_travel.agent.prompts import PromptLoader
from gogo_travel.agent.runtime.events import EventBus
from gogo_travel.agent.runtime.hooks import HookChain, HookContext
from gogo_travel.agent.runtime.hooks_builtin import (
    DynamicTimeInjectionHook,
    ExecutionLoggerHook,
    ProgressNotifierHook,
    TokenUsageHook,
)
from gogo_travel.agent.runtime.react import ReActAgent
from gogo_travel.agent.runtime.toolkit import ToolContext, Toolkit
from gogo_travel.agent.subagents.base import MASTER_DESCRIPTION, SUBAGENT_SPECS
from gogo_travel.agent.tools.deps import ToolDeps
from gogo_travel.agent.tools.planner import register_planner_tools
from gogo_travel.agent.tools.review import register_review_tools
from gogo_travel.agent.tools.travel_tools import (
    register_booking_tools,
    register_destination_tools,
    register_interaction_tools,
    register_order_tools,
    register_policy_tools,
    register_reimbursement_tools,
    register_user_tools,
)
from gogo_travel.core.logging import get_logger
from gogo_travel.core.settings import Settings
from gogo_travel.domain.enums import EventType
from gogo_travel.domain.ports import LLMClient
from gogo_travel.infrastructure.resilience import CircuitBreakerRegistry
from gogo_travel.observability.metrics import RuntimeMetrics

logger = get_logger(__name__)

SubAgentHandler = Callable[[ToolContext, str, str], Awaitable[str]]


class AgentFactory:
    def __init__(
        self,
        *,
        settings: Settings,
        llm: LLMClient,
        bus: EventBus,
        prompt_loader: PromptLoader | None = None,
        extra_tool_registrars: dict[str, Callable[[Toolkit, ToolDeps], None]] | None = None,
    ) -> None:
        self.settings = settings
        self.llm = llm
        self.bus = bus
        self.loader = prompt_loader or PromptLoader(settings.prompts_dir)
        self.extra_tool_registrars = extra_tool_registrars or {}
        self.metrics = RuntimeMetrics()
        self.breaker_registry: CircuitBreakerRegistry | None = None
        if settings.tool_cb_enabled:
            self.breaker_registry = CircuitBreakerRegistry(
                failure_threshold=settings.tool_cb_failure_threshold,
                cooldown_seconds=settings.tool_cb_cooldown_seconds,
                max_cooldown_seconds=settings.tool_cb_max_cooldown_seconds,
            )

    def breaker_status(self) -> dict[str, str]:
        if self.breaker_registry is None:
            return {}
        return self.breaker_registry.status()

    def _new_toolkit(self) -> Toolkit:
        monitored = set(self.settings.tool_cb_monitored) if self.breaker_registry is not None else None
        return Toolkit(
            breaker_registry=self.breaker_registry,
            monitored_tools=monitored,
            metrics=self.metrics,
        )

    def _register_groups(self, toolkit: Toolkit, groups: tuple[str, ...], deps: ToolDeps) -> None:
        def _planner(tk: Toolkit, _deps: ToolDeps) -> None:
            register_planner_tools(tk)

        def _review(tk: Toolkit, _deps: ToolDeps) -> None:
            register_review_tools(tk)

        registrars: dict[str, Callable[[Toolkit, ToolDeps], None]] = {
            "user": register_user_tools,
            "order": register_order_tools,
            "policy": register_policy_tools,
            "booking": register_booking_tools,
            "destination": register_destination_tools,
            "reimbursement": register_reimbursement_tools,
            "planner": _planner,
            "review": _review,
        }
        for group in groups:
            if group in registrars:
                registrars[group](toolkit, deps)
            elif group in self.extra_tool_registrars:
                self.extra_tool_registrars[group](toolkit, deps)
            else:
                logger.debug("tool_group_skipped", group=group)

    def build(self, name: str, *, deps: ToolDeps, session_id: str) -> ReActAgent:
        if name == "master":
            return self._build_master(deps=deps, session_id=session_id)
        spec = SUBAGENT_SPECS.get(name)
        if spec is None:
            raise KeyError(f"unknown agent: {name}")
        toolkit = self._new_toolkit()
        self._register_groups(toolkit, spec.tool_groups, deps)
        register_interaction_tools(toolkit, deps)
        return self._assemble(
            name=name,
            system_prompt=self.loader.load(spec.prompt),
            toolkit=toolkit,
            deps=deps,
            session_id=session_id,
        )

    def _build_master(self, *, deps: ToolDeps, session_id: str) -> ReActAgent:
        toolkit = self._new_toolkit()
        register_user_tools(toolkit, deps)
        register_interaction_tools(toolkit, deps)
        descriptions = "\n".join(f"- {spec.name}: {spec.description}" for spec in SUBAGENT_SPECS.values())

        async def sub_agent(ctx: ToolContext, agent_name: str, input: str) -> str:
            if agent_name not in SUBAGENT_SPECS:
                return f"未知子智能体: {agent_name}，可用: {', '.join(SUBAGENT_SPECS)}"
            if self.bus is not None and session_id:
                await self.bus.publish(EventType.AGENT_SWITCH, session_id, {"agent": agent_name})
            child = self.build(agent_name, deps=deps, session_id=session_id)
            child_ctx = HookContext(
                session_id=session_id,
                user_id=deps.user_id,
                agent_name=agent_name,
                state=ctx.state if isinstance(ctx.state, dict) else {},
                cancel_event=getattr(
                    ctx, "cancel_event", HookContext(session_id="", user_id="", agent_name="").cancel_event
                ),
            )
            result = await child.run(input, ctx=child_ctx, emit_message=False, history=[])
            return result.text or "（子智能体未返回内容）"

        toolkit.add(
            "subAgent",
            "调用子智能体处理具体差旅任务，返回子智能体的文字结果",
            sub_agent,
            properties={
                "agent_name": {"type": "string", "enum": list(SUBAGENT_SPECS.keys())},
                "input": {"type": "string"},
            },
            required=["agent_name", "input"],
            group="subagent",
        )
        prompt = self.loader.load("master").replace("{{subagents}}", descriptions)
        return self._assemble(name="master", system_prompt=prompt, toolkit=toolkit, deps=deps, session_id=session_id)

    def _assemble(
        self, *, name: str, system_prompt: str, toolkit: Toolkit, deps: ToolDeps, session_id: str
    ) -> ReActAgent:
        if deps.memory_text:
            system_prompt = f"{system_prompt}\n\n## 用户长期记忆（供参考，不要逐条复述）\n{deps.memory_text}"
        hooks = HookChain(
            [
                ProgressNotifierHook(self.bus),
                TokenUsageHook(self.metrics),
                DynamicTimeInjectionHook(),
                ExecutionLoggerHook(),
            ]
        )
        return ReActAgent(
            name=name,
            system_prompt=system_prompt,
            llm=self.llm,
            toolkit=toolkit,
            hooks=hooks,
            max_iterations=self.settings.agent_max_iterations,
            bus=self.bus,
            session_id=session_id,
            user_id=deps.user_id,
        )

    @staticmethod
    def describe_agents() -> list[dict[str, str]]:
        items = [{"name": "master", "display_name": "总协调", "description": MASTER_DESCRIPTION}]
        items.extend(
            {"name": spec.name, "display_name": spec.display_name, "description": spec.description}
            for spec in SUBAGENT_SPECS.values()
        )
        return items
