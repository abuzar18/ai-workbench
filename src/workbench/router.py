"""Picks the agent (domain expert) and the model for a task. Heuristic first: zero extra model loads."""
from __future__ import annotations
import json
import re
from dataclasses import dataclass
from .agents.spec import AgentSpec
from .config import Config

TIERS = ["fast", "main", "quality"]
HARD_HINTS = ("architecture", "design a system", "prove", "derive", "in depth", "trade-off", "tradeoff",
              "research report", "refactor", "step-by-step plan", "strategy for")


@dataclass
class Route:
    agent: AgentSpec
    tier: str
    model: str | None
    matched: bool
    reason: str


def _hit(trigger: str, text: str) -> bool:
    if " " in trigger or not trigger.isascii():
        return trigger in text
    return re.search(rf"(?<![\w]){re.escape(trigger)}(?:s|es|ed|ing)?(?![\w])", text) is not None


MEDIA_FILE = re.compile(r"\.(mp4|mov|mkv|webm|avi|m4v|dvr|mp3|wav|m4a)\b", re.I)


def score(task: str, spec: AgentSpec) -> int:
    t = task.lower()
    s = sum(1 for k in spec.triggers if _hit(k, t))
    if spec.name == "shorts_editor" and MEDIA_FILE.search(t):
        s += 5          # an attached video/audio file is the strongest signal: "gaming" in the text once sent it to the ideas agent
    return s


def pick_agent(task: str, specs: list[AgentSpec], forced: str | None = None) -> tuple[AgentSpec, bool, str]:
    by_name = {s.name: s for s in specs}
    if forced:
        if forced not in by_name:
            raise KeyError(f"unknown agent '{forced}'. Known: {', '.join(by_name)}")
        return by_name[forced], True, f"agent '{forced}' chosen by you"
    ranked = sorted(((score(task, s), s) for s in specs if s.name != "generalist"), key=lambda x: -x[0])
    if ranked and ranked[0][0] > 0:
        return ranked[0][1], True, f"matched '{ranked[0][1].name}' ({ranked[0][0]} keyword hits)"
    return by_name.get("generalist", specs[0]), False, "no specialist matched, using generalist"


def llm_pick_agent(llm, cfg: Config, task: str, specs: list[AgentSpec], model: str) -> AgentSpec | None:
    menu = "\n".join(f"- {s.name}: {s.description}" for s in specs)
    try:
        raw = llm.chat(f"Task: {task}\n\nPick the best agent. Reply JSON {{\"agent\": \"name\"}} or "
                       f"{{\"agent\": \"none\"}}.\n{menu}", model=model, json_mode=True)
        name = json.loads(raw).get("agent")
    except Exception:
        return None
    return next((s for s in specs if s.name == name), None)


def pick_model(cfg: Config, spec: AgentSpec, task: str, installed: set[str], *, allow_slow: bool,
               forced_key: str | None = None) -> tuple[str, str | None, str]:
    """Returns (tier, model_name_or_None, reason). Falls back along the tier chain to what's installed."""
    notes = []
    if forced_key:
        tier = forced_key
    else:
        tier = spec.model_tier
        hard = len(task) > 700 or any(h in task.lower() for h in HARD_HINTS)
        if hard and tier == "main" and allow_slow:
            tier = "quality"; notes.append("hard task -> quality model")
        elif tier == "quality" and not allow_slow:
            tier = "main"; notes.append("quality model needs --slow, using main")
        if tier == "main" and cfg.router.prefer_small and spec.name not in cfg.router.big_agents:
            tier = "fast"; notes.append("speed profile: small model")
    i = TIERS.index(tier) if tier in TIERS else 1
    chain = [TIERS[i]] + TIERS[:i][::-1] + TIERS[i + 1:]
    if tier == "quality" and not allow_slow and not forced_key:
        chain = [t for t in chain if t != "quality"]
    for t in chain:
        name = getattr(cfg.models, t).name
        if name in installed:
            if t != tier:
                notes.append(f"{getattr(cfg.models, tier).name} not installed -> {name}")
            return t, name, "; ".join(notes) or f"{t} tier"
    return tier, None, "no configured model is installed"
