"""Agent tools for the self-built skill book (skillbook.py): save a working command as an instant skill, list, forget."""
from __future__ import annotations
import json
from .base import register, Ctx
from .. import skillbook


def parse_steps(steps):
    """Steps as a list, from whatever the small model sent: a list, a JSON string, a JSON string with extra text after it
    ('Extra data' error in the real run), a single step object, or {"steps": [...]}."""
    if isinstance(steps, str):
        s = steps.strip()
        start = min([i for i in (s.find("["), s.find("{")) if i >= 0] or [0])
        try:
            steps, _ = json.JSONDecoder().raw_decode(s[start:])
        except json.JSONDecodeError as e:
            raise ValueError(f"steps must be a JSON list like [{{\"action\": \"media_key\", \"args\": {{\"action\": \"next\"}}}}] ({e})")
    if isinstance(steps, dict):
        steps = steps.get("steps", [steps])
    return steps if isinstance(steps, list) else []


@register("save_skill", "Save a PC command you just did as an INSTANT SKILL, so next time it runs in milliseconds without you. "
          "phrases: 6-12 ways the user says it (English, Roman Hinglish/Urdu, Hindi, Urdu script). steps: JSON list of "
          "{\"action\": ..., \"args\": {...}} using ONLY: " + "; ".join(skillbook.ACTIONS.values()),
          {"name": {"type": "string"}, "phrases": {"type": "array", "items": {"type": "string"}},
           "steps": {"type": "string"}, "reply": {"type": "string"}}, ("name", "phrases", "steps"))
def save_skill(ctx: Ctx, name: str, phrases: list, steps, reply: str = "") -> str:
    plan = parse_steps(steps)
    sk = skillbook.save_skill(ctx.cfg, name, list(phrases or []), plan, reply)
    return f"saved skill '{sk['name']}' ({len(sk['steps'])} steps, {len(sk['phrases'])} phrases). It now runs instantly."


@register("list_skills", "List the instant skills you built (name, phrases, steps, uses).", {}, ())
def list_skills(ctx: Ctx) -> str:
    rows = skillbook.load(ctx.cfg)
    if not rows:
        return "no self-built skills yet"
    return "\n".join(f"- {s['name']}: {', '.join(s['phrases'][:4])} | {len(s['steps'])} steps | used {s.get('uses', 0)}x"
                     + ("" if s.get("tested", True) else " | untested") for s in rows)


@register("forget_skill", "Delete one of your self-built instant skills by name.", {"name": {"type": "string"}}, ("name",))
def forget_skill(ctx: Ctx, name: str) -> str:
    return f"forgot '{name}'" if skillbook.forget(ctx.cfg, name) else f"no skill named '{name}'"
