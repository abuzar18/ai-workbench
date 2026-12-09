"""One entry point: route -> (describe images) -> agent loop -> polish -> log."""
from __future__ import annotations
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from . import humanize
from .agents.factory import propose_agent, propose_improvement
from .agents.loop import build_system, run_agent
from .agents.memory import Lessons, RunLog
from .agents.spec import AgentSpec, AgentStore
from .config import Config
from .llm import Ollama
from .voice import lang_name, to_speakable
from .router import llm_pick_agent, pick_agent, pick_model
from .tools import Ctx, ToolBox


FILE_DONE = re.compile(r"^(?:wrote|downloaded|saved) (.+?\.\w{2,4})(?::|\s\(|$)")


def team_outputs(steps: list[dict]) -> list[str]:
    """Workspace files the team's tools wrote ('wrote exports/x.mp4: ...' -> exports/x.mp4)."""
    out = []
    for s in steps:
        m = FILE_DONE.match(str(s.get("result", "")))
        if m:
            out.append(m.group(1))
    return out


@dataclass
class RunResult:
    id: str
    answer: str
    agent: str
    model: str
    reason: str
    matched: bool
    steps: list[dict] = field(default_factory=list)
    lint_left: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    spoken: str = ""
    lang: str | None = None


class Assistant:
    def __init__(self, cfg: Config, llm: Ollama | None = None):
        self.cfg = cfg
        self.llm = llm or Ollama(cfg)
        self.store = AgentStore(cfg)
        self.lessons = Lessons(cfg)
        self.runs = RunLog(cfg)
        self.toolbox = ToolBox(Ctx(cfg, self.llm))

    # ------------------------------------------------------------------ ask
    def ask(self, task: str, *, images: tuple | list = (), agent: str | None = None,
            model_key: str | None = None, allow_slow: bool | None = None,
            on_step: Callable[[dict], None] | None = None, lang: str | None = None,
            via_voice: bool = False, context: str = "", route_llm: bool = True) -> RunResult:
        cfg = self.cfg
        ctx = self.toolbox.ctx
        ctx.actions_used, ctx.auto_approve, ctx.shot = 0, False, None   # fresh budget + fresh approvals per task
        ctx.visited, ctx.outputs, ctx.lang, ctx.task = set(), [], lang, task
        specs = self.store.list_active()
        installed = self.llm.installed()
        spec, matched, why_agent = pick_agent(task, specs, agent)
        if not matched and not agent and cfg.router.use_llm and route_llm:
            _, m, _ = pick_model(cfg, specs[0], task, installed, allow_slow=False, forced_key="fast" if cfg.router.prefer_small else "main")
            if m and (guess := llm_pick_agent(self.llm, cfg, task, specs, m)):
                spec, matched, why_agent = guess, True, f"model picked '{guess.name}'"
        slow = cfg.router.allow_slow if allow_slow is None else allow_slow
        tier, model, why_model = pick_model(cfg, spec, task, installed, allow_slow=slow, forced_key=model_key)
        if model is None:
            raise RuntimeError("None of your configured models are installed. Run: ollama list, then edit config.yaml")

        full_task = task
        if images:
            vname = cfg.models.vision.name
            if vname not in installed:
                raise RuntimeError(f"vision model '{vname}' is not installed (ollama pull {vname})")
            ws = Ctx(cfg, self.llm).workspace / "_inputs"
            ws.mkdir(parents=True, exist_ok=True)
            notes = []
            for i, img in enumerate(images, 1):
                src = Path(img)
                dst = ws / src.name
                if src.resolve() != dst.resolve():
                    shutil.copy2(src, dst)
                desc = self.llm.vision(f"The user's request is: {task}\nDescribe this image in detail and "
                                       "transcribe all visible text exactly.", [dst])
                notes.append(f"[Attached image {i} saved as _inputs/{dst.name}]\n{desc}")
            full_task = task + "\n\n" + "\n\n".join(notes)

        style = humanize.style_guide(cfg) if spec.human_voice else None
        hints = []
        if lang and not lang.lower().startswith("en"):
            hints.append(f"The user is speaking {lang_name(lang)}. Reply in {lang_name(lang)}.")
        if context:
            hints.append(f"[CONTEXT] {context}")
        if via_voice:
            hints.append("[VOICE] The user may be listening: start with a 1-2 sentence spoken summary (that part is read aloud), then give the COMPLETE answer in text (for reviews, ratings or advice: strengths, gaps, concrete improvements). The text is on their screen, so never cut it short.")
        try:
            from .importers import context_for
            if past := context_for(cfg, task):
                hints.append(past)
        except Exception:   # a broken/missing KB must never block a task
            pass
        from . import playbooks
        from .orchestrator import Team, needs_team
        try:
            from .mcp_client import menu
            if conn := menu(cfg):                               # connected services (MCP) the agent may call
                hints.append(conn)
        except Exception:
            pass
        try:
            from .skillpacks import brief_for as pack_brief
            if pack := pack_brief(cfg, task):                   # expert method for this kind of task (SKILL.md packs)
                hints.append(pack)
        except Exception:
            pass
        if needs_team(cfg, task, spec.name) and not agent:       # big / multi-part: a team of specialists in parallel
            answer, steps, meta = Team(self, model, on_step, lang).run(full_task, "\n".join(hints))
            run = RunResult(self.runs.new_id(), answer, "team", model,
                            f"team of {len(meta['plan'])} (reviewer {meta['score']:.0f}/10); {why_model}", True, steps, [],
                            outputs=list(dict.fromkeys(ctx.outputs + team_outputs(steps))),
                            spoken=to_speakable(answer, cfg.voice.speak_max_chars), lang=lang)
            self.runs.save({"id": run.id, "ts": time.time(), "task": task, "agent": "team", "model": model, "reason": run.reason,
                            "steps": steps, "answer": answer, "rating": None, "note": "", "team": meta})
            return run
        try:
            from .cloud import active
            from .agents.loop import STRONG_GUIDE
            if (c := active(cfg)) and c["use_for"] == "all":   # a strong cloud model: the full working method + every capability
                hints.insert(0, STRONG_GUIDE)
        except Exception:
            pass
        if exp := playbooks.brief_for(cfg, task):              # learn BEFORE: what worked / failed on similar tasks
            hints.append(exp)
        system = build_system(spec, self.lessons.get(spec.name), style, "\n".join(hints))
        try:
            answer, steps = run_agent(self.llm, self.toolbox, spec, full_task, model=model, system=system,
                                      max_steps=spec.max_steps or cfg.agents.max_steps, on_step=on_step)
        except Exception as e:
            playbooks.record(cfg, task, agent=spec.name, ok=False, error=f"{type(e).__name__}: {e}")
            raise
        failed_last = bool(steps) and str(steps[-1].get("result", "")).startswith("ERROR")
        playbooks.record(cfg, task, agent=spec.name, ok=bool(answer) and not failed_last, tools=[s["tool"] for s in steps],
                         error=str(steps[-1]["result"])[:200] if failed_last else "")
        left: list[str] = []
        if spec.human_voice and answer:
            answer, issues = humanize.polish(self.llm, cfg, answer, model=model)
            left = [f"{i.kind}: {i.detail}" for i in issues]
        run = RunResult(self.runs.new_id(), answer, spec.name, model, f"{why_agent}; {why_model}", matched, steps, left,
                        outputs=list(dict.fromkeys(ctx.outputs)), spoken=to_speakable(answer, cfg.voice.speak_max_chars),
                        lang=lang)
        self.runs.save({"id": run.id, "ts": time.time(), "task": task, "agent": spec.name, "model": model,
                        "reason": run.reason, "steps": steps, "answer": answer, "rating": None, "note": ""})
        return run

    # ------------------------------------------------------------- feedback
    def feedback(self, run_id: str, rating: int, note: str = "") -> None:
        run = self.runs.load(run_id)
        run["rating"], run["note"] = rating, note
        self.runs.save(run)
        if note.strip():  # lessons come only from YOUR words, never from web or tool content
            self.lessons.add(run["agent"], ("avoid: " if rating <= 3 else "keep doing: ") + note)

    # --------------------------------------------------------------- agents
    def _factory_model(self) -> str:
        installed = self.llm.installed()
        if self.cfg.default_model in installed:                  # the model that is already loaded: never swap to a second one for housekeeping
            return self.cfg.default_model
        for t in ("main", "fast", "quality"):
            if (n := getattr(self.cfg.models, t).name) in installed:
                return n
        raise RuntimeError("no configured model installed")

    def new_agent(self, request: str) -> AgentSpec:
        return propose_agent(self.llm, self.cfg, self.store, request, self._factory_model())

    def improve_agent(self, name: str) -> AgentSpec:
        return propose_improvement(self.llm, self.cfg, self.store, name, self._factory_model())

    # ------------------------------------------------------------- momentum
    def momentum(self) -> str:
        """Daily card built ONLY from today's logged runs (nothing invented)."""
        midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        runs = [r for r in self.runs.recent(None, 300) if r.get("ts", 0) >= midnight]
        if not runs:
            return "No runs logged today, so there is nothing to summarize."
        lines = [f"- [{r['agent']}] task: {r['task'][:140]} | result: {(r.get('answer') or '')[:200]!r} | rating: {r.get('rating')}"
                 for r in reversed(runs)][:40]
        prompt = ("Write today's momentum card from this run log ONLY. Sections: Done today (actions), "
                  "Conversations/topics, Open items, Top 3 priorities for tomorrow (based on open items). "
                  "Short bullets, no invented facts.\n\n" + "\n".join(lines))
        card = self.llm.chat(prompt, system="You write crisp daily progress cards.", model=self._factory_model())
        out = Ctx(self.cfg, self.llm).workspace / "momentum"
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{time.strftime('%Y-%m-%d')}.md").write_text(card, encoding="utf-8")
        return card
