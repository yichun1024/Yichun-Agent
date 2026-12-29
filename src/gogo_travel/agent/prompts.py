"""Prompt loader with {{include: ...}} fragments, cycle detection and version hashing."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

INCLUDE_PATTERN = re.compile(r"\{\{\s*include:([\w\-./]+)\s*\}\}")


class PromptError(ValueError):
    pass


class PromptLoader:
    def __init__(self, root: str | Path = "resources/prompts") -> None:
        self.root = Path(root)
        self._cache: dict[str, str] = {}

    def _read(self, relative: str, stack: tuple[str, ...]) -> str:
        if relative in stack:
            raise PromptError(f"prompt include cycle detected: {' -> '.join((*stack, relative))}")
        path = self.root / relative
        if not path.exists():
            path = self.root / f"{relative}.md"
        if not path.exists():
            raise PromptError(f"prompt not found: {relative}")
        text = path.read_text(encoding="utf-8")

        def _replace(match: re.Match[str]) -> str:
            target = match.group(1).strip()
            if not target.endswith(".md"):
                target = f"{target}.md"
            return self._read(target, (*stack, relative)).strip()

        return INCLUDE_PATTERN.sub(_replace, text)

    def load(self, name: str) -> str:
        key = name if name.endswith(".md") else f"{name}.md"
        if key not in self._cache:
            self._cache[key] = self._read(key, ())
        return self._cache[key]

    def version(self, name: str) -> str:
        return hashlib.sha256(self.load(name).encode("utf-8")).hexdigest()[:12]

    def clear_cache(self) -> None:
        self._cache.clear()
