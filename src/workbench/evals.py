"""Self-evaluation: `wb eval` runs a fixed set of REAL tasks (evals/tasks.yaml) through the normal assistant, checks every result
automatically (tools called, files made, words in the answer, time) and compares the score with the previous run, so every change
to prompts, tools or models is measured instead of guessed. Results: data/evals/<time>.json."""
from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path
import yaml
from .config import Config


def load_tasks(cfg: Config, only: str = "") -> list[dict]:
    p = cfg.root / "evals" / "tasks.yaml"
    tasks = yaml.safe_load(p.read_text(encoding="utf-8")) or []
    return [t for t in tasks if not only or only in t["id"]]


def check(t: dict, answer: str, steps: list[dict], seconds: float, ws: Path, skill: str | None = None) -> list[str]:
    """Failed checks as readable strings ([] = passed)."""
    c, fails = t.get("checks", {}), []
    tools = [s.get("tool") for s in steps]
    blob = (answer + "\n" + "\n".join(str(s.get("result", "")) for s in steps)).lower()
    for name in c.get("tools", []):
        if name not in tools:
            fails.append(f"did not call {name}")
    if c.get("any_tool") and not set(c["any_tool"]) & set(tools):
        fails.append(f"called none of {c['any_tool']}")
    for f in c.get("files", []):
        if not (ws / f).exists():
            fails.append(f"no file {f}")
    for w in c.get("contains", []):
        if str(w).lower() not in blob:
            fails.append(f"missing '{w}'")
    for w in c.get("not_contains", []):
        if str(w).lower() in blob:
            fails.append(f"should not say '{w}'")
    if c.get("max_seconds") and seconds > c["max_seconds"]:
        fails.append(f"too slow ({seconds:.0f}s > {c['max_seconds']}s)")
    if c.get("skill") and skill != c["skill"]:
        fails.append(f"skill {skill!r} instead of {c['skill']!r}")
    return fails


def _setup(cfg: Config, t: dict, ws: Path) -> None:
    for f in t.get("checks", {}).get("files", []):
        (ws / f).unlink(missing_ok=True)                 # a file left from the last run must not count as a pass
    if t.get("setup") == "clip":
        out = ws / "edits" / "eval_clip.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=8", "-f", "lavfi",
                        "-i", "sine=frequency=400:duration=8", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                        str(out)], check=True, capture_output=True)


def run(cfg: Config, only: str = "", say=print, assistant=None) -> dict:
    from .tools import Ctx
    ws = Ctx(cfg, None).workspace
    tasks = load_tasks(cfg, only)
    rows = []
    from .mcp_client import servers
    have = servers(cfg)
    for t in tasks:
        if t.get("requires_server") and t["requires_server"] not in have:
            say(f"  SKIP  {t['id']:<22} (connector '{t['requires_server']}' not added: wb mcp preset {t['requires_server']})")
            continue
        _setup(cfg, t, ws)
        t0, steps, answer, skill, err = time.time(), [], "", None, ""
        try:
            if t.get("kind") == "skill":
                from . import skills
                m = skills.match(t["task"])
                skill = m[0] if m else None
                answer = skill or ""
            else:
                from .assistant import Assistant
                a = assistant or Assistant(cfg)
                r = a.ask(t["task"], on_step=steps.append, route_llm=True)
                answer = r.answer
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        secs = time.time() - t0
        fails = ([f"crashed: {err}"] if err else []) + check(t, answer, steps, secs, ws, skill)
        rows.append({"id": t["id"], "ok": not fails, "fails": fails, "seconds": round(secs, 1), "tools": [s.get("tool") for s in steps]})
        say(f"  {'PASS' if not fails else 'FAIL'}  {t['id']:<22} {secs:6.1f}s  {'; '.join(fails)}")
    d = cfg.resolve("data/evals")
    d.mkdir(parents=True, exist_ok=True)
    prev = sorted(d.glob("*.json"))
    result = {"time": time.strftime("%Y-%m-%d %H:%M"), "passed": sum(r["ok"] for r in rows), "total": len(rows), "rows": rows}
    (d / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    line = f"Score: {result['passed']}/{result['total']}"
    if prev and not only:
        old = json.loads(prev[-1].read_text(encoding="utf-8"))
        line += f"  (last run {old['passed']}/{old['total']} at {old['time']})"
    say(line)
    return result
