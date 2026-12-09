from __future__ import annotations
import re
import shutil
import time
from pathlib import Path
from typing import Literal
import yaml
from pydantic import BaseModel, Field, field_validator
from ..config import Config

SLUG = re.compile(r"^[a-z][a-z0-9_-]{2,40}$")


class AgentSpec(BaseModel):
    name: str
    description: str
    triggers: list[str] = Field(default_factory=list)
    system_prompt: str = Field(min_length=60, max_length=4000)
    tools: list[str] = Field(default_factory=list)
    model_tier: Literal["fast", "main", "quality"] = "main"
    human_voice: bool = False
    think: bool = False
    require_tool: bool = False     # the agent may not answer before using at least one tool (stops 'I can see your screen' without looking)
    max_steps: int | None = None   # overrides agents.max_steps for long jobs
    replaces: str | None = None   # set on improvement proposals
    notes: str = ""

    @field_validator("name")
    @classmethod
    def _slug(cls, v: str) -> str:
        if not SLUG.match(v):
            raise ValueError("name must be a lowercase slug like 'tax-helper'")
        return v

    @field_validator("triggers")
    @classmethod
    def _trig(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(t.strip().lower() for t in v if t.strip()))[:60]   # was 20: later triggers were silently dropped


class AgentStore:
    """active/ = in use. proposed/ = waiting for your approval. history/ = backups of replaced agents."""

    def __init__(self, cfg: Config):
        base = cfg.resolve(cfg.paths.agents)
        self.active, self.proposed, self.history = base / "active", base / "proposed", base / "history"
        for d in (self.active, self.proposed, self.history):
            d.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _load(p: Path) -> AgentSpec:
        return AgentSpec(**yaml.safe_load(p.read_text(encoding="utf-8")))

    @staticmethod
    def _dump(spec: AgentSpec, p: Path) -> None:
        tmp = p.with_name(p.name + ".tmp")          # atomic: a crash can't leave a half-written agent file
        tmp.write_text(yaml.safe_dump(spec.model_dump(exclude_none=True), allow_unicode=True, sort_keys=False,
                                      width=100), encoding="utf-8")
        tmp.replace(p)

    @staticmethod
    def _check(name: str) -> str:
        if not isinstance(name, str) or not SLUG.match(name):      # blocks '../..' style names from the HTTP API
            raise KeyError(f"invalid agent name '{name}'")
        return name

    def _list(self, folder: Path) -> list[AgentSpec]:
        out = []
        for p in sorted(folder.glob("*.yaml")):
            try:
                out.append(self._load(p))
            except Exception:                        # one broken file must not take every task down with it
                continue
        return out

    def list_active(self) -> list[AgentSpec]:
        return self._list(self.active)

    def list_proposed(self) -> list[AgentSpec]:
        return self._list(self.proposed)

    def get(self, name: str, proposed: bool = False) -> AgentSpec:
        self._check(name)
        p = (self.proposed if proposed else self.active) / f"{name}.yaml"
        if not p.exists():
            raise KeyError(f"no {'proposed ' if proposed else ''}agent named '{name}'")
        return self._load(p)

    def save_proposed(self, spec: AgentSpec) -> Path:
        p = self.proposed / f"{spec.name}.yaml"
        self._dump(spec, p)
        return p

    def approve(self, name: str) -> AgentSpec:
        spec = self.get(name, proposed=True)
        target = self.active / f"{name}.yaml"
        if target.exists():  # keep a backup so any change can be rolled back
            shutil.copy2(target, self.history / f"{name}.{int(time.time())}.yaml")
        spec.replaces = None
        self._dump(spec, target)
        (self.proposed / f"{name}.yaml").unlink()
        return spec

    def reject(self, name: str) -> None:
        self._check(name)
        (self.proposed / f"{name}.yaml").unlink(missing_ok=True)
