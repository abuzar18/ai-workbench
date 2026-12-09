"""Lessons: short notes from your feedback, injected into that agent's future prompts."""
from __future__ import annotations
import json
import os
import time
import uuid
from pathlib import Path
from ..config import Config


class Lessons:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.dir = cfg.resolve(cfg.paths.memory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def _file(self, agent: str) -> Path:
        return self.dir / f"{agent}.md"

    def add(self, agent: str, text: str) -> None:
        with self._file(agent).open("a", encoding="utf-8") as f:
            f.write(f"- {text.strip()}\n")

    def get(self, agent: str) -> str:
        p = self._file(agent)
        if not p.exists():
            return ""
        text = p.read_text(encoding="utf-8")
        return text[-self.cfg.agents.lessons_chars:]  # newest lessons win when over budget


class RunLog:
    def __init__(self, cfg: Config):
        self.dir = cfg.resolve(cfg.paths.runs)
        self.dir.mkdir(parents=True, exist_ok=True)

    def new_id(self) -> str:
        return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]

    def save(self, run: dict) -> None:
        p = self.dir / f"{run['id']}.json"
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")       # atomic write: readers never see a half-written run
        tmp.write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)

    def load(self, run_id: str) -> dict:
        return json.loads((self.dir / f"{run_id}.json").read_text(encoding="utf-8"))

    def recent(self, agent: str | None = None, n: int = 10) -> list[dict]:
        runs = []
        for p in sorted(self.dir.glob("*.json"), reverse=True):
            try:
                r = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if agent is None or r.get("agent") == agent:
                runs.append(r)
            if len(runs) >= n:
                break
        return runs
