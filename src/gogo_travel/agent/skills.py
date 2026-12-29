"""Skill discovery and allowlisted shell execution."""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gogo_travel.core.logging import get_logger

logger = get_logger(__name__)

SKILL_KEY_ENV: dict[str, str] = {
    "tuniu-cli": "TUNIU_API_KEY",
    "flight-manager": "FLIGHT_API_KEY",
    "flyai": "FLYAI_API_KEY",
    "rolling-go-hotel": "RGH_TOKEN",
}

SUSPICIOUS_ARG = re.compile(r"[\r\n\x00]")


@dataclass
class Skill:
    name: str
    description: str
    instructions: str
    references: list[str] = field(default_factory=list)
    root: Path | None = None

    def brief(self) -> str:
        return f"{self.name}: {self.description}"


@dataclass
class SkillResult:
    ok: bool
    command: list[str] = field(default_factory=list)
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    error: str | None = None


class SkillLoader:
    def __init__(self, root: str | Path = "resources/skills") -> None:
        self.root = Path(root)
        self._skills: dict[str, Skill] | None = None

    @staticmethod
    def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
        if text.startswith("---"):
            parts = text.split("---", 2)
            if len(parts) == 3:
                meta: dict[str, str] = {}
                for line in parts[1].strip().splitlines():
                    if ":" in line:
                        key, value = line.split(":", 1)
                        meta[key.strip()] = value.strip()
                return meta, parts[2].strip()
        return {}, text.strip()

    def load_all(self) -> dict[str, Skill]:
        if self._skills is not None:
            return self._skills
        skills: dict[str, Skill] = {}
        if self.root.exists():
            for skill_dir in sorted(self.root.iterdir()):
                skill_md = skill_dir / "SKILL.md"
                if not skill_dir.is_dir() or not skill_md.exists():
                    continue
                meta, body = self._parse_frontmatter(skill_md.read_text(encoding="utf-8"))
                name = meta.get("name") or skill_dir.name
                refs_dir = skill_dir / "references"
                references = sorted(p.name for p in refs_dir.glob("*.md")) if refs_dir.exists() else []
                skills[name] = Skill(
                    name=name,
                    description=meta.get("description", ""),
                    instructions=body,
                    references=references,
                    root=skill_dir,
                )
        self._skills = skills
        return skills

    def get(self, name: str) -> Skill | None:
        return self.load_all().get(name)

    def names(self) -> list[str]:
        return sorted(self.load_all().keys())

    def catalog_prompt(self) -> str:
        return "\n".join(f"- {skill.brief()}" for skill in self.load_all().values())


class SkillShellExecutor:
    def __init__(
        self,
        *,
        allowed_binaries: tuple[str, ...] = ("tuniu-cli", "flight-manager", "flyai", "rolling-go-hotel"),
        timeout_seconds: float = 15.0,
        max_output_chars: int = 4000,
        workdir: str | Path | None = None,
    ) -> None:
        self.allowed_binaries = set(allowed_binaries)
        self.timeout_seconds = timeout_seconds
        self.max_output_chars = max_output_chars
        self.workdir = Path(workdir) if workdir else None

    def validate(self, command: list[str]) -> str | None:
        if not command:
            return "命令不能为空"
        binary = Path(str(command[0])).name
        if binary.lower().endswith(".exe"):
            binary = binary[:-4]
        if binary not in self.allowed_binaries:
            return f"命令不在白名单中: {command[0]}"
        for arg in command:
            if SUSPICIOUS_ARG.search(str(arg)):
                return "命令参数包含非法控制字符"
        return None

    @staticmethod
    def inject_key(skill_name: str, env: dict[str, str], api_key: str) -> dict[str, str]:
        merged = dict(env)
        env_name = SKILL_KEY_ENV.get(skill_name)
        if env_name:
            merged[env_name] = api_key
        return merged

    async def run(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: str | Path | None = None,
        timeout: float | None = None,
    ) -> SkillResult:
        error = self.validate(command)
        if error:
            return SkillResult(ok=False, command=command, error=error)
        merged_env = os.environ.copy()
        if env:
            merged_env.update(env)
        workdir = str(cwd or self.workdir) if (cwd or self.workdir) else None
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=workdir,
                env=merged_env,
            )
        except FileNotFoundError:
            return SkillResult(ok=False, command=command, error=f"未找到可执行程序: {command[0]}")
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout or self.timeout_seconds)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return SkillResult(ok=False, command=command, error="命令执行超时")
        stdout = stdout_b.decode("utf-8", errors="replace")[: self.max_output_chars]
        stderr = stderr_b.decode("utf-8", errors="replace")[: self.max_output_chars]
        logger.info("skill_command", binary=command[0], exit_code=proc.returncode, args=command[1:3])
        return SkillResult(
            ok=proc.returncode == 0, command=command, exit_code=proc.returncode, stdout=stdout, stderr=stderr
        )

    def as_tool_handler(self) -> Any:
        async def run_skill(
            ctx: Any, skill_name: str, args: list[str] | None = None, env: dict[str, str] | None = None
        ) -> dict[str, Any]:
            if skill_name not in self.allowed_binaries:
                return {"ok": False, "error": f"未授权的 Skill: {skill_name}"}
            result = await self.run([skill_name, *(args or [])], env=env)
            return {
                "ok": result.ok,
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "error": result.error,
            }

        return run_skill
