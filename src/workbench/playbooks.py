"""Learn BEFORE the task, not after: every finished task leaves a playbook (what worked) or a warning (what failed), and the next
similar task starts with them in its instructions.

Why: skills/lessons saved only after success were useless exactly when a task failed. Here a run is recorded either way:
- single agent: the agent + the tool sequence that produced files/answers, or the error it hit;
- team (orchestrator): the plan (subtasks, agents) and the reviewer's score + problems.
`brief_for(task)` finds the closest past tasks (word overlap + sequence similarity, no model, ~ms) and returns a short block:
"Similar task done before: ... steps that worked ... mistakes to avoid ...". Stored in data/memory/playbooks.json (last 300)."""
from __future__ import annotations
import difflib
import json
import os
import re
import time
from pathlib import Path
from .config import Config

MAX = 300
STOP = set("the a an and or to of in on for with is are be this that it my me i you please karo kar do ko ka ki ke se mein me hai".split())


def _path(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / "playbooks.json"


def words(text: str) -> set[str]:
    return {w for w in re.findall(r"[\w']+", (text or "").lower()) if len(w) > 2 and w not in STOP and not w.isdigit()}


def load(cfg: Config) -> list[dict]:
    try:
        return json.loads(_path(cfg).read_text(encoding="utf-8")).get("items", [])
    except (OSError, json.JSONDecodeError):
        return []


def _save(cfg: Config, items: list[dict]) -> None:
    from . import locks
    p = _path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    with locks.file_lock(p.with_suffix(".lock")):
        cur = load(cfg)
        cur.extend(items)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"items": cur[-MAX:]}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)


def record(cfg: Config, task: str, *, agent: str, ok: bool, tools: list[str] | None = None, plan: list[dict] | None = None,
           score: float | None = None, problems: list[str] | None = None, error: str = "") -> None:
    """Never raises: memory must not break a task."""
    try:
        seq = [t for t in (tools or []) if t]
        compact = [t for i, t in enumerate(seq) if i == 0 or t != seq[i - 1]][:14]       # 'win_look, win_look, win_look' -> once
        _save(cfg, [{"task": task[:400], "agent": agent, "ok": bool(ok), "tools": compact, "plan": plan or [],
                     "score": score, "problems": [p[:200] for p in (problems or [])][:5], "error": error[:200], "ts": time.time()}])
    except Exception:
        pass


def similar(cfg: Config, task: str, n: int = 3, cutoff: float = 0.34) -> list[dict]:
    w = words(task)
    if not w:
        return []
    scored = []
    for it in load(cfg):
        iw = words(it["task"])
        if not iw:
            continue
        overlap = len(w & iw) / len(w | iw)
        seq = difflib.SequenceMatcher(None, " ".join(sorted(w)), " ".join(sorted(iw))).ratio()
        s = 0.6 * overlap + 0.4 * seq
        if s >= cutoff:
            scored.append((s, it))
    scored.sort(key=lambda x: -x[0])
    return [it for _, it in scored[:n]]


def brief_for(cfg: Config, task: str) -> str:
    """The 'learn before' block injected into the agent/planner instructions ('' when nothing similar was done before)."""
    rows = similar(cfg, task)
    if not rows:
        return ""
    lines = ["[EXPERIENCE] Similar tasks done before (use what worked, avoid what failed):"]
    for it in rows:
        head = f'- "{it["task"][:90]}" -> {"WORKED" if it["ok"] else "FAILED"} with agent {it["agent"]}'
        if it.get("score") is not None:
            head += f", reviewer score {it['score']}/10"
        lines.append(head)
        if it.get("plan"):
            lines.append("  plan: " + " | ".join(f"{p.get('agent')}: {p.get('title', '')[:50]}" for p in it["plan"][:5]))
        if it.get("tools") and it["ok"]:
            lines.append("  tools that worked, in order: " + ", ".join(it["tools"]))
        for prob in it.get("problems", [])[:3]:
            lines.append(f"  avoid: {prob}")
        if it.get("error"):
            lines.append(f"  it failed with: {it['error'][:150]}")
    return "\n".join(lines)
