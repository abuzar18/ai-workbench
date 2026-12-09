"""Team mode: one big task -> a planner splits it, a prompt engineer writes each specialist's instructions, specialists (existing
or NEW ad-hoc agents) work in parallel on the GPU, a reviewer checks the result against the request and sends weak parts back
once, a synthesizer writes the final answer.

Why: a small local model given one huge prompt misses parts; several focused agents with short, precise instructions do each
part better and run at the same time (Ollama serves them side by side: OLLAMA_NUM_PARALLEL), which is also what fills the GPU.
Small tasks never come here (the router's normal single-agent path is faster).

Every model call returns JSON that is validated; anything malformed falls back to a safe default (one subtask = the original
task), so team mode can never be worse than the single agent. The plan + reviewer verdict are saved as a playbook
(playbooks.py) so the next similar task starts with them."""
from __future__ import annotations
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable
from .agents.loop import build_system, run_agent
from .agents.spec import AgentSpec
from .config import Config

MULTI = re.compile(r"\b(and then|then|after that|also|plus|as well as|phir|uske baad|aur phir|saath hi|sath mein|step \d|"
                   r"first|second|finally)\b|^\s*(\d+[.)]|[-*•])\s", re.I | re.M)
TEAM_WORDS = re.compile(r"\b(full|complete|end to end|detailed report|research and write|in depth|comprehensive|project|campaign|"
                        r"team|multi.?agent|plan and|poora|mukammal|sab kuch)\b", re.I)
SOLO_AGENTS = {"computer_operator"}          # drives the real desktop: one sequence, not a team
SAVE_ONLY = re.compile(r"^\s*(save|store|export|write (it |the \w+ )?to (a )?(file|disk|markdown)|create (the )?(\.?md|markdown) file)\b", re.I)

PLANNER = """You are the PLANNER of a team of AI specialists. Split the user's request into 2-5 subtasks that together fully satisfy
it. Each subtask must be doable by ONE specialist with tools in a few steps. Independent subtasks get "needs": [] so they run in
parallel; a subtask that uses others' results lists their ids in "needs". Put a final "combine/produce" subtask only if a
deliverable must be assembled from the others. If the request is actually simple, return exactly ONE subtask.
Every specialist SAVES ITS OWN deliverable with write_file (reports/guides as .md in exports/): never create a subtask only to
save, move, open or show a file, and never use a desktop/PC-control specialist for writing or research.
Partial but honest beats nothing: plan so the deliverable is ALWAYS produced from whatever is found, with missing facts marked.
Specialists (use the exact name) - or "new" with a "role" when none fits (a prompt engineer will write its instructions):
{agents}
{experience}
Return JSON only:
{{"goal": "one sentence", "deliverable": "what the user gets at the end (files, answer)",
  "subtasks": [{{"id": "s1", "title": "short", "agent": "name or new", "role": "only for new", "needs": [],
                "brief": "exactly what to do, with the concrete inputs from the request",
                "output": "what to hand back", "done_when": "a checkable condition"}}]}}"""

ENGINEER = """You are a PROMPT ENGINEER for small local language models (4-8B parameters). For each subtask write the instructions
its specialist will follow. Small models need: a one-line role, the exact steps in order (numbered), which tools to call with which
arguments, the exact output format, 2-3 checks before answering, and what is forbidden (inventing facts/numbers/files, asking the
user questions, stopping early). Use the user's real inputs (file names, URLs, numbers) verbatim. 80-220 words each, imperative,
no fluff. WEB FACTS: tell the specialist to call research(question) FIRST (one call: several search engines + reads the pages,
shops included) and fetch_url only for one specific page; never web_search alone. PARTIAL RESULTS: the specialist must always
hand back what it found (with sources) and mark missing facts "not found" - never return nothing because one fact is missing;
a writer always writes and saves the deliverable from the data it has, marking gaps. Write in English; the specialist answers in the user's language: {lang}.
Return JSON only: {{"prompts": {{"<id>": "<instructions>", ...}}}}"""

REVIEWER = """You are a strict REVIEWER. Check the team's work against the user's request and each subtask's done_when. Use the
TOOL FACTS as ground truth (claims not supported by them are problems). Score 1-10 (8+ = the user would be satisfied).
A deliverable that exists, uses real sourced data and clearly marks what was not found scores 6-8; a missing deliverable
(nothing written/saved) scores 3 or less. Ask for a redo of what can be fixed (e.g. "write and save the guide from s1's data").
Return JSON only: {"score": n, "ok": true|false, "problems": ["short concrete problem", ...],
"redo": [{"id": "<subtask id>", "fix": "exact instruction to fix it"}]}   (redo only subtasks that can be fixed by redoing them)"""

SYNTH = """You write the FINAL answer for the user from the team's results. Lead with the result (files made, the answer), then the
key details (give every concrete fact the results found, with its source), then anything that could not be done. Use ONLY facts in the results and tool facts; never add new claims. Keep the
user's language ({lang}). No mention of 'subtasks', 'agents' or the team."""


from .llm import STR, NUM, BOOL, arr, obj  # noqa: E402
PLAN_SCHEMA = obj({"goal": STR, "deliverable": STR, "subtasks": {**arr(obj({
    "id": STR, "title": STR, "agent": STR, "role": STR, "needs": arr(STR), "brief": STR, "output": STR, "done_when": STR})),
    "minItems": 1, "maxItems": 5}})
REVIEW_SCHEMA = obj({"score": NUM, "ok": BOOL, "problems": arr(STR), "redo": arr(obj({"id": STR, "fix": STR}))})


def engineer_schema(ids: list[str]) -> dict:
    """Exactly one instruction string per subtask id (no missing or invented ids)."""
    return obj({"prompts": obj({i: STR for i in ids})})


def needs_team(cfg: Config, task: str, agent_name: str = "") -> bool:
    t = cfg.team
    if not t.enabled or agent_name in SOLO_AGENTS:
        return False
    if len(task) >= t.min_chars:
        return True
    return bool(TEAM_WORDS.search(task)) or len(MULTI.findall(task)) >= 2


def _json(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


def valid_plan(plan: dict, agents: dict[str, AgentSpec], task: str, max_sub: int = 5) -> list[dict]:
    """Normalise the planner's JSON; on anything broken fall back to one subtask = the whole request."""
    subs, seen = [], set()
    for i, s in enumerate((plan.get("subtasks") or [])[:max_sub]):
        if not isinstance(s, dict):
            continue
        sid = re.sub(r"[^a-z0-9_]", "", str(s.get("id") or f"s{i + 1}").lower()) or f"s{i + 1}"
        if sid in seen:
            sid = f"s{i + 1}"
        seen.add(sid)
        agent = str(s.get("agent") or "generalist").strip().lower()
        role = str(s.get("role") or "").strip()[:60]
        if agent != "new" and agent not in agents:
            agent, role = "new", role or agent
        subs.append({"id": sid, "title": str(s.get("title") or sid)[:80], "agent": agent, "role": role,
                     "needs": [str(n) for n in (s.get("needs") or []) if isinstance(n, (str, int))],
                     "brief": str(s.get("brief") or task)[:1500], "output": str(s.get("output") or "the result")[:300],
                     "done_when": str(s.get("done_when") or "the brief is fully done")[:300]})
    ids = {s["id"] for s in subs}
    for s in subs:
        s["needs"] = [n for n in s["needs"] if n in ids and n != s["id"]]
    for s in list(subs):            # a subtask that only saves/exports a file: fold it into the subtask that makes the content
        if len(subs) > 1 and SAVE_ONLY.search(s["title"]) and s["needs"]:
            src = next((x for x in subs if x["id"] == s["needs"][-1]), None)
            if src:
                src["brief"] += f"\nThen SAVE it yourself with write_file ({s['brief'][:200]})."
                subs.remove(s)
                for x in subs:
                    x["needs"] = [src["id"] if n == s["id"] else n for n in x["needs"] if n != x["id"]]
    if not subs:
        return [{"id": "s1", "title": "do the task", "agent": "generalist", "role": "", "needs": [], "brief": task,
                 "output": "the complete result", "done_when": "the request is fully satisfied"}]
    return subs


def waves(subs: list[dict]) -> list[list[dict]]:
    """Dependency order: each wave runs in parallel; a cycle is broken by running the rest together."""
    done, left, out = set(), list(subs), []
    while left:
        ready = [s for s in left if all(n in done for n in s["needs"])] or left[:]
        out.append(ready)
        done |= {s["id"] for s in ready}
        left = [s for s in left if s["id"] not in done]
    return out


class Team:
    def __init__(self, assistant, model: str, on_step: Callable[[dict], None] | None = None, lang: str | None = None):
        self.a, self.cfg, self.llm, self.model = assistant, assistant.cfg, assistant.llm, model
        self.on_step, self.lang = on_step, lang or "the user's language"
        self.steps: list[dict] = []
        self.outputs: list[str] = []

    def _emit(self, s: dict) -> None:
        self.steps.append(s)
        if self.on_step:
            self.on_step(s)

    def _chat(self, system: str, prompt: str, schema: dict | None = None) -> dict:
        """A failed or malformed model call returns {} (every caller has a safe default): one bad call never sinks the team.
        With a schema Ollama forces the reply into that exact shape (the planner can no longer return a broken plan)."""
        from .llm import chat_json
        try:
            return chat_json(self.llm, prompt, system=system, schema=schema, model=self.model)
        except Exception as e:
            self._emit({"tool": "team_note", "args": {}, "result": f"model call failed, using a safe default: {type(e).__name__}: {e}"[:200]})
            return {}

    def agents(self) -> dict[str, AgentSpec]:
        """Specialists the planner may use (the desktop operator drives the real PC: never a team member)."""
        return {s.name: s for s in self.a.store.list_active() if s.name not in SOLO_AGENTS}

    # ------------------------------------------------------------------ plan
    def plan(self, task: str, context: str = "") -> tuple[dict, list[dict]]:
        from . import playbooks
        agents = self.agents()
        menu = "\n".join(f"- {n}: {s.description[:110]}" for n, s in agents.items())
        exp = playbooks.brief_for(self.cfg, task)
        raw = self._chat(PLANNER.format(agents=menu, experience=exp), task + (f"\n[context] {context[:1500]}" if context else ""),
                         PLAN_SCHEMA)
        subs = valid_plan(raw, agents, task, self.cfg.team.max_subtasks)
        self._emit({"tool": "team_plan", "args": {"subtasks": len(subs)},
                    "result": " | ".join(f"{s['id']} {s['agent'] if s['agent'] != 'new' else 'new:' + s['role']}: {s['title']}" for s in subs)})
        return raw, subs

    def engineer(self, task: str, subs: list[dict]) -> dict[str, str]:
        raw = self._chat(ENGINEER.format(lang=self.lang), json.dumps({"request": task, "subtasks": subs}, ensure_ascii=False),
                         engineer_schema([s["id"] for s in subs]))
        prompts = raw.get("prompts") if isinstance(raw.get("prompts"), dict) else {}
        out = {}
        for s in subs:
            p = str(prompts.get(s["id"], "")).strip()
            out[s["id"]] = p if len(p) >= 60 else (f"Role: {s['role'] or s['agent']}. Do this: {s['brief']}\nReturn: {s['output']}\n"
                                                   f"Check before answering: {s['done_when']}. Never invent facts, numbers or files.")
        return out

    # ------------------------------------------------------------------ run one specialist
    def _spec(self, s: dict, prompt: str) -> AgentSpec:
        agents = self.agents()
        if s["agent"] in agents:
            return agents[s["agent"]]
        base = agents.get("generalist") or next(iter(agents.values()))
        name = re.sub(r"[^a-z0-9_-]", "-", ("adhoc-" + (s["role"] or "specialist")).lower())[:40].strip("-")
        return AgentSpec(name=name if len(name) >= 3 else "adhoc-specialist", description=s["role"] or "ad-hoc specialist",
                         system_prompt=(prompt + "\n")[:3900].ljust(60), tools=list(base.tools), model_tier="main")

    def run_sub(self, s: dict, prompt: str, inputs: dict[str, str], fix: str = "") -> str:
        from .tools import Ctx, ToolBox
        spec = self._spec(s, prompt)
        ctx = Ctx(self.cfg, self.llm)
        ctx.lang = self.a.toolbox.ctx.lang
        ctx.task = self.a.toolbox.ctx.task
        tb = ToolBox(ctx)
        deps = "\n\n".join(f"[Result of {k}]\n{v[:2500]}" for k, v in inputs.items() if k in s["needs"])
        brief = (f"{s['brief']}\nDeliver: {s['output']}\nDone when: {s['done_when']}" + (f"\n\n{deps}" if deps else "")
                 + (f"\n\nREVIEWER SAYS FIX THIS: {fix}" if fix else ""))
        extra = f"[SPECIALIST INSTRUCTIONS from the prompt engineer]\n{prompt}"
        try:
            from .skillpacks import brief_for as pack_brief
            if pack := pack_brief(self.cfg, s["brief"], budget=1600):
                extra += "\n\n" + pack
        except Exception:
            pass
        system = build_system(spec, self.a.lessons.get(spec.name), None, extra)

        def step(x: dict) -> None:
            self._emit({**x, "agent": f"{s['id']} {spec.name}"})
        answer, _ = run_agent(self.llm, tb, spec, brief, model=self.model, system=system,
                              max_steps=min(spec.max_steps or self.cfg.agents.max_steps, self.cfg.team.max_steps), on_step=step)
        self.outputs.extend(ctx.outputs)
        return answer or "(no answer)"

    def run_wave(self, wave: list[dict], prompts: dict[str, str], results: dict[str, str], fixes: dict[str, str] | None = None) -> None:
        fixes = fixes or {}
        from .cloud import slots
        with ThreadPoolExecutor(max(1, min(slots(self.cfg, "team"), len(wave)))) as ex:
            futs = {s["id"]: ex.submit(self.run_sub, s, prompts[s["id"]], results, fixes.get(s["id"], "")) for s in wave}
            for sid, f in futs.items():
                try:
                    results[sid] = f.result()
                except Exception as e:                 # one specialist failing must not sink the team
                    results[sid] = f"(failed: {type(e).__name__}: {e})"

    # ------------------------------------------------------------------ review + final
    def facts(self) -> str:
        from .jobs import tool_facts
        return tool_facts(self.steps).replace("\n---\n**Done by the tools:**\n", "") or "(no files were written)"

    def review(self, task: str, subs: list[dict], results: dict[str, str]) -> dict:
        body = json.dumps({"request": task, "subtasks": [{"id": s["id"], "title": s["title"], "done_when": s["done_when"],
                                                          "result": results.get(s["id"], "")[:1500]} for s in subs],
                           "tool_facts": self.facts()}, ensure_ascii=False)
        v = self._chat(REVIEWER, body, REVIEW_SCHEMA)
        try:
            score = max(1.0, min(float(v.get("score", 5)), 10.0))
        except (TypeError, ValueError):
            score = 5.0
        ids = {s["id"] for s in subs}
        redo = [r for r in (v.get("redo") or []) if isinstance(r, dict) and r.get("id") in ids][:3]
        verdict = {"score": score, "ok": bool(v.get("ok", score >= 8)) and score >= 7,
                   "problems": [str(p)[:200] for p in (v.get("problems") or [])][:6], "redo": redo}
        self._emit({"tool": "team_review", "args": {}, "result": f"score {score:.0f}/10" +
                    (f"; problems: {'; '.join(verdict['problems'])}" if verdict["problems"] else "")})
        return verdict

    def synthesize(self, task: str, subs: list[dict], results: dict[str, str], verdict: dict) -> str:
        if len(subs) == 1 and not verdict["problems"]:
            return results[subs[0]["id"]]
        body = json.dumps({"request": task, "results": {s["title"]: results.get(s["id"], "")[:3000] for s in subs},
                           "tool_facts": self.facts(), "open_problems": verdict["problems"] if not verdict["ok"] else []},
                          ensure_ascii=False)
        try:
            text = (self.llm.chat(body, system=SYNTH.format(lang=self.lang), model=self.model, think=False) or "").strip()
        except Exception:
            text = ""
        return text or "\n\n".join(f"## {s['title']}\n{results.get(s['id'], '')}" for s in subs)

    def run(self, task: str, context: str = "") -> tuple[str, list[dict], dict]:
        t0 = time.time()
        _, subs = self.plan(task, context)
        prompts = self.engineer(task, subs)
        results: dict[str, str] = {}
        for wave in waves(subs):
            self.run_wave(wave, prompts, results)
        verdict = self.review(task, subs, results)
        first_problems = list(verdict["problems"])               # what went wrong the first time = what to learn
        if not verdict["ok"] and verdict["redo"]:                 # one improvement round, the redo subtasks again in parallel
            fixes = {r["id"]: str(r.get("fix", ""))[:500] for r in verdict["redo"]}
            self.run_wave([s for s in subs if s["id"] in fixes], prompts, results, fixes)
            verdict = self.review(task, subs, results)
        answer = self.synthesize(task, subs, results, verdict)
        meta = {"plan": [{k: s[k] for k in ("id", "title", "agent", "role", "needs")} for s in subs], "score": verdict["score"],
                "problems": verdict["problems"], "seconds": round(time.time() - t0, 1)}
        from . import playbooks
        learned = list(dict.fromkeys(first_problems + verdict["problems"]))
        playbooks.record(self.cfg, task, agent="team", ok=verdict["score"] >= 7, plan=meta["plan"], score=verdict["score"],
                         problems=learned, tools=[s.get("tool", "") for s in self.steps])
        named = {s["agent"] for s in subs if s["agent"] != "new"}
        for p in learned[:3]:                                      # lessons for the agents that will meet this again
            for ag in sorted(named):
                if re.search(r"\b(" + "|".join(re.escape(s["id"]) for s in subs if s["agent"] == ag) + r")\b", p) or len(named) == 1:
                    self.a.lessons.add(ag, f"Reviewer on a similar task: {p}")
        return answer, self.steps, meta
