"""Tool dependencies shared by all tool builders."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from gogo_travel.core.settings import Settings


@dataclass
class ToolDeps:
    session: AsyncSession
    user_id: str
    settings: Settings
    storage: Any | None = None
    bus: Any | None = None
    memory_text: str = ""
