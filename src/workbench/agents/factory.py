"""Creates and improves agents as PROPOSALS. Nothing becomes active until you approve it.

Why not let the system rewrite itself freely? Web pages and files can contain hidden instructions;
an agent that edits its own prompt or tools unattended can be steered by them. A human approval
step (plus automatic backups) keeps self-improvement safe and reversible.
"""
from __future__ import annotations
import json
from ..config import Config
from ..tools import REGISTRY
from .memory import Lessons, RunLog
from .spec import AgentSpec, AgentStore


def _tool_menu() -> str:
    return "\n".join(f"- {t.name}: {t.description}" for t in REGISTRY.values())


def _json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    return json.loads(text)


def propose_agent(llm, cfg: Config, store: AgentStore, request: str, model: str) -> AgentSpec:
    system = ("You design specialist AI agents. Reply with ONLY a JSON object with keys: "
              "name (lowercase slug), description (one line), triggers (6-12 lowercase keywords a user "
              "message would contain), system_prompt (the agent's expert instructions: domain knowledge, "
              "method, quality bar, what it must never do; 120-300 words), tools (subset of the menu), "
              "model_tier (fast|main|quality), human_voice (true if it writes text people will publish).\n"
              f"Tool menu:\n{_tool_menu()}\nPrefer 3-6 tools. Never claim credentials; require evidence, not hype.")
    raw = llm.chat(f"Create an expert agent for: {request}", system=system, model=model, json_mode=True, think=False)
    data = _json(raw)
    spec = AgentSpec(**{k: v for k, v in data.items() if k in AgentSpec.model_fields and k not in ("replaces", "notes")})
    unknown = [t for t in spec.tools if t not in REGISTRY]
    if unknown:
        spec.tools = [t for t in spec.tools if t in REGISTRY]
        spec.notes = f"dropped unknown tools: {unknown}"
    if spec.name in {a.name for a in store.list_active()}:
        spec.name = f"{spec.name}-2"
    store.save_proposed(spec)
    return spec


def propose_improvement(llm, cfg: Config, store: AgentStore, name: str, model: str) -> AgentSpec:
    current = store.get(name)
    lessons = Lessons(cfg).get(name)
    runs = [r for r in RunLog(cfg).recent(name, 20) if r.get("rating") is not None]
    bad = [f"- rated {r['rating']}: task='{r['task'][:120]}' note='{r.get('note','')[:160]}'"
           for r in runs if r["rating"] <= 3][:6]
    good = [f"- rated {r['rating']}: note='{r.get('note','')[:160]}'" for r in runs if r["rating"] >= 4][:4]
    if not (bad or lessons):
        raise ValueError(f"no feedback or lessons for '{name}' yet. Rate some runs first (wb feedback).")
    prompt = (f"Current system prompt:\n{current.system_prompt}\n\nLessons:\n{lessons or '(none)'}\n\n"
              f"Low-rated runs:\n{chr(10).join(bad) or '(none)'}\nHigh-rated runs:\n{chr(10).join(good) or '(none)'}\n\n"
              "Revise the system prompt so these problems stop happening. Keep what works. "
              'Reply ONLY JSON: {"system_prompt": "...", "change_summary": "..."}')
    data = _json(llm.chat(prompt, system="You improve AI agent instructions conservatively.", model=model,
                          json_mode=True, think=False))
    new = current.model_copy(update={"system_prompt": data["system_prompt"], "replaces": name,
                                     "notes": f"change: {data.get('change_summary','')[:300]}"})
    AgentSpec(**new.model_dump())  # validate
    store.save_proposed(new)
    return new
