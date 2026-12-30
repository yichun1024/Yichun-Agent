"""Conversation insights: rule-based title derivation plus optional LLM title and follow-up suggestions."""

from __future__ import annotations

import json
import re
from typing import Any

from gogo_travel.core.logging import get_logger
from gogo_travel.core.settings import Settings
from gogo_travel.domain.ports import LLMClient

logger = get_logger(__name__)

DEFAULT_TITLE = "新对话"
TITLE_MAX_CHARS = 18

_PREFIXES: tuple[str, ...] = (
    "你好，",
    "你好,",
    "你好 ",
    "您好，",
    "您好,",
    "请问",
    "请帮我",
    "帮我",
    "麻烦",
    "我想",
    "我要",
    "给我",
)

TITLE_SYSTEM_PROMPT = """你是会话标题生成器。根据用户的第一条消息，生成一个不超过 12 个字的中文标题，概括对话主题。
要求：只输出标题本身，不加引号、不加标点、不解释。"""

SUGGESTION_SYSTEM_PROMPT = """你是差旅助手的追问推荐器。根据最近的对话主题，给出 3 个用户接下来可能想问的简短中文问题。
要求：只输出 JSON 数组，例如 ["问题1","问题2","问题3"]，每个不超过 20 字，不要输出其它内容。"""

SUGGESTIONS_BY_AGENT: dict[str, tuple[str, ...]] = {
    "info": ("帮我查一下目的地的天气", "上海住宿标准是多少？", "帮我规划一次去上海的行程"),
    "itinerary_manage": ("帮我创建一张差旅单", "查看我最近的差旅单", "帮我提交差旅单审批"),
    "itinerary_plan": ("帮我优化这个行程方案", "按这个方案帮我预订", "审核一下这个行程是否合规"),
    "itinerary_review": ("帮我修改行程中的问题", "按审核通过的方案预订", "帮我规划去杭州的行程"),
    "booking": ("查看我的预订记录", "帮我查询去北京的航班", "取消最近的预订"),
    "reimbursement": ("帮我整理发票生成报销单", "报销需要哪些材料？", "查看我的差旅单"),
    "master": ("帮我规划去上海的行程", "查一下我的差旅单", "上海住宿标准是多少？"),
}


def derive_title(message: str, *, max_len: int = TITLE_MAX_CHARS) -> str:
    """Deterministic title fallback: strip greeting/politeness prefixes, keep the first sentence, trim length."""
    text = re.sub(r"\s+", " ", (message or "").strip())
    text = text.strip("，。！？,.!?；;：:~～ ")
    for prefix in _PREFIXES:
        if text.startswith(prefix):
            text = text[len(prefix) :].lstrip("，, 。")
            break
    if not text:
        return DEFAULT_TITLE
    first_sentence = re.split(r"[。！？!?\n；;]", text)[0].strip() or text
    if len(first_sentence) <= max_len:
        return first_sentence
    return first_sentence[: max_len - 1] + "…"


def fallback_suggestions(agent: str) -> list[str]:
    return list(SUGGESTIONS_BY_AGENT.get(agent, SUGGESTIONS_BY_AGENT["master"]))


class ConversationInsights:
    def __init__(self, llm: LLMClient, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    async def generate_title(self, message: str) -> str:
        try:
            response = await self.llm.complete(
                [
                    {"role": "system", "content": TITLE_SYSTEM_PROMPT},
                    {"role": "user", "content": message[:1000]},
                ],
                model=self.settings.llm_fast_model,
                temperature=0.3,
            )
            raw = (response.content or "").strip()
            first = raw.splitlines()[0].strip() if raw else ""
            cleaned = first.strip("\"'“”「」《》 ").strip("。！？.!?")
            if 1 <= len(cleaned) <= 24:
                return cleaned[:24]
        except Exception as exc:  # noqa: BLE001
            logger.warning("title_generation_failed", error=str(exc))
        return derive_title(message)

    async def generate_suggestions(self, *, last_message: str, agent: str, recent_context: str = "") -> list[str]:
        try:
            response = await self.llm.complete(
                [
                    {"role": "system", "content": SUGGESTION_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"最近对话：\n{recent_context}\n\n助手类型：{agent}\n用户最后一句：{last_message[:500]}",
                    },
                ],
                model=self.settings.llm_fast_model,
                temperature=0.5,
            )
            items = self._parse_suggestions(response.content)
            if items:
                return items
        except Exception as exc:  # noqa: BLE001
            logger.warning("suggestion_generation_failed", error=str(exc))
        return fallback_suggestions(agent)

    @staticmethod
    def _parse_suggestions(content: str) -> list[str]:
        text = (content or "").strip()
        if not text:
            return []
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text).strip()
        data: Any = None
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            match = re.search(r"\[.*\]", text, re.S)
            if match:
                try:
                    data = json.loads(match.group(0))
                except json.JSONDecodeError:
                    data = None
        if not isinstance(data, list):
            return []
        items: list[str] = []
        for item in data:
            if isinstance(item, str):
                question = item.strip()
                if question and len(question) <= 40 and question not in items:
                    items.append(question)
            if len(items) >= 3:
                break
        return items
