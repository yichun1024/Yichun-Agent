"""Sub-agent specifications: names, descriptions, prompts and tool groups."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentSpec:
    name: str
    display_name: str
    description: str
    prompt: str
    tool_groups: tuple[str, ...]


MASTER_DESCRIPTION = "总协调智能体：理解用户目标，按需委派子智能体并整合最终答复"

SUBAGENT_SPECS: dict[str, AgentSpec] = {
    "itinerary_manage": AgentSpec(
        name="itinerary_manage",
        display_name="差旅单管理",
        description="差旅申请单的创建、提交审批、查询、取消，以及用户档案查询与更新",
        prompt="itinerary_manage",
        tool_groups=("user", "order", "policy"),
    ),
    "itinerary_plan": AgentSpec(
        name="itinerary_plan",
        display_name="行程规划",
        description="往返行程规划、交通与酒店方案比价，输出经济/舒适/时效/均衡四类方案",
        prompt="itinerary_plan",
        tool_groups=("user", "policy", "planner"),
    ),
    "itinerary_review": AgentSpec(
        name="itinerary_review",
        display_name="行程审核",
        description="对行程方案做完整性、时间、出发目的地、预算、偏好、路径六维审核",
        prompt="itinerary_review",
        tool_groups=("policy", "review"),
    ),
    "booking": AgentSpec(
        name="booking",
        display_name="预订执行",
        description="查询已有预订记录、取消预订，以及预订前的合规确认",
        prompt="booking",
        tool_groups=("user", "booking", "order", "policy"),
    ),
    "info": AgentSpec(
        name="info",
        display_name="信息查询",
        description="差旅政策/住宿标准精确查询、景点与出行信息问答、天气与签证查询",
        prompt="info",
        tool_groups=("policy", "destination", "knowledge"),
    ),
    "reimbursement": AgentSpec(
        name="reimbursement",
        display_name="报销处理",
        description="收集发票信息、生成报销单草稿并校验重复报销",
        prompt="reimbursement",
        tool_groups=("user", "reimbursement"),
    ),
}
