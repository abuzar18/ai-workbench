"""Team mode (orchestrator.py) + learn-before playbooks."""
import json
import threading
import time
from workbench import orchestrator as orch, playbooks
from workbench.assistant import Assistant


class RoleLLM:
    """Answers by role (planner / engineer / reviewer / synth / specialist). Thread-safe; records concurrency."""
    def __init__(self, plan, review_scores=(9,), redo=None):
        self.plan, self.scores, self.redo = plan, list(review_scores), redo or []
        self.calls, self.lock, self.active, self.peak, self.briefs = [], threading.Lock(), 0, 0, []

    def installed(self):
        return {"qwen3:8b", "qwen3.5:4b", "qwen3-vl:8b"}

    def chat(self, prompt, *, system=None, model=None, images=None, think=False, json_mode=False):
        s = system or ""
        with self.lock:
            self.calls.append(s[:20])
        if "PLANNER" in s:
            return json.dumps(self.plan)
        if "PROMPT ENGINEER" in s:
            ids = [x["id"] for x in json.loads(prompt)["subtasks"]]
            return json.dumps({"prompts": {i: f"Role: expert for {i}. 1) Do the brief exactly. 2) Return the result. Never invent facts. "
                                               f"Check every claim before answering." for i in ids}})
        if "REVIEWER" in s:
            sc = self.scores.pop(0) if self.scores else 9
            return json.dumps({"score": sc, "ok": sc >= 8, "problems": [] if sc >= 8 else ["s2 is missing the numbers"],
                               "redo": self.redo if sc < 8 else []})
        if "FINAL answer" in s:
            return "FINAL: " + " + ".join(sorted(json.loads(prompt)["results"].values()))
        return "{}"

    def message(self, messages, *, model, tools=None, think=False, json_mode=False):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.15)                                      # long enough that parallel specialists overlap
        user = messages[1]["content"]
        with self.lock:
            self.active -= 1
            self.briefs.append(user)
        tag = user.split("\n")[0][:30]
        return {"role": "assistant", "content": f"done[{tag}]" + (" with numbers" if "FIX THIS" in user else "")}


PLAN = {"goal": "g", "deliverable": "a report", "subtasks": [
    {"id": "s1", "title": "research prices", "agent": "researcher", "needs": [], "brief": "find prices of RTX GPUs", "output": "table",
     "done_when": "3 prices with sources"},
    {"id": "s2", "title": "research benchmarks", "agent": "researcher", "needs": [], "brief": "find benchmarks", "output": "list",
     "done_when": "fps numbers"},
    {"id": "s3", "title": "write report", "agent": "writer", "needs": ["s1", "s2"], "brief": "write the buying guide", "output": "report",
     "done_when": "covers price and fps"}]}


def test_needs_team_only_for_big_or_multi_part(cfg):
    assert not orch.needs_team(cfg, "what is the capital of france")
    assert orch.needs_team(cfg, "research GPU prices, then compare benchmarks, and finally write a buying guide")
    assert orch.needs_team(cfg, "x " * 200)
    assert not orch.needs_team(cfg, "open notepad and then type hello, then save it", "computer_operator")   # desktop = one sequence
    cfg.team.enabled = False
    assert not orch.needs_team(cfg, "x " * 200)


def test_plan_validation_fallbacks():
    agents = {"researcher": object(), "writer": object()}
    subs = orch.valid_plan({"subtasks": [{"id": "a", "agent": "astrologer", "brief": "b", "needs": ["zz", "a"]}]}, agents, "task")
    assert subs[0]["agent"] == "new" and subs[0]["role"] == "astrologer" and subs[0]["needs"] == []   # unknown agent -> ad-hoc; bad deps dropped
    assert orch.valid_plan({}, agents, "the task")[0]["brief"] == "the task"                           # broken JSON -> one subtask
    w = orch.waves(orch.valid_plan(PLAN, {"researcher": 1, "writer": 1}, "t"))
    assert [[s["id"] for s in x] for x in w] == [["s1", "s2"], ["s3"]]


def test_team_runs_parallel_reviews_and_records_playbook(cfg):
    llm = RoleLLM(PLAN)
    a = Assistant(cfg, llm)
    steps = []
    r = a.ask("research GPU prices, then compare benchmarks, and finally write a buying guide", on_step=steps.append)
    assert r.agent == "team" and r.answer.startswith("FINAL:") and "reviewer 9/10" in r.reason
    assert llm.peak >= 2                                                     # s1 and s2 ran at the same time
    s3 = next(b for b in llm.briefs if b.startswith("write the buying guide"))
    assert "[Result of s1]" in s3 and "[Result of s2]" in s3                 # dependencies were handed over
    assert [s["tool"] for s in steps][:1] == ["team_plan"] and steps[-1]["tool"] == "team_review"
    pb = playbooks.load(cfg)[-1]
    assert pb["agent"] == "team" and pb["ok"] and [p["agent"] for p in pb["plan"]] == ["researcher", "researcher", "writer"]
    assert "plan: researcher: research prices" in playbooks.brief_for(cfg, "research laptop prices then write a buying guide")


def test_reviewer_sends_weak_part_back_once(cfg):
    llm = RoleLLM(PLAN, review_scores=(5, 9), redo=[{"id": "s2", "fix": "add fps numbers"}])
    r = Assistant(cfg, llm).ask("research GPU prices, then compare benchmarks, and finally write a buying guide")
    assert "reviewer 9/10" in r.reason and "with numbers" in r.answer
    assert sum(1 for c in llm.calls if c.startswith("You are a strict REV")) == 2
    assert "Reviewer on a similar task: s2 is missing the numbers" in a_lessons(cfg, "researcher")


def a_lessons(cfg, agent):
    from workbench.agents.memory import Lessons
    return Lessons(cfg).get(agent)


def test_new_adhoc_agent_gets_the_engineered_prompt(cfg):
    plan = {"subtasks": [{"id": "s1", "agent": "new", "role": "SEO keyword analyst", "brief": "find keywords", "needs": []},
                         {"id": "s2", "agent": "writer", "brief": "write it", "needs": ["s1"]}]}
    llm = RoleLLM(plan)
    a = Assistant(cfg, llm)
    team = orch.Team(a, "qwen3:8b")
    spec = team._spec({"id": "s1", "agent": "new", "role": "SEO keyword analyst"}, "Role: expert. " * 10)
    assert spec.name.startswith("adhoc-seo") and "Role: expert" in spec.system_prompt and spec.tools


def test_single_agent_learns_before_from_a_failure(cfg):
    playbooks.record(cfg, "make a valorant short from my clip", agent="shorts_editor", ok=False,
                     error="ERROR: FileNotFoundError: clips/x.mp4")
    playbooks.record(cfg, "make a valorant short from my new clip", agent="shorts_editor", ok=True, tools=["find_highlights", "make_short", "make_short"])
    b = playbooks.brief_for(cfg, "valorant short banao from this clip")
    assert "FAILED" in b and "FileNotFoundError" in b and "tools that worked, in order: find_highlights, make_short" in b
    assert playbooks.brief_for(cfg, "what is the weather in lahore") == ""


def test_deps_ensure_and_use_library(cfg, monkeypatch):
    from workbench import deps
    from workbench.tools import REGISTRY, Ctx
    assert deps.ensure("json").__name__ == "json"                     # already importable: no pip
    calls = []
    monkeypatch.setattr(deps.subprocess, "run", lambda cmd, **k: calls.append(cmd) or type("R", (), {"returncode": 1, "stderr": "no net", "stdout": ""})())
    try:
        deps.ensure("surely_not_a_module_xyz", "surely-not-a-module-xyz")
        raise AssertionError("must raise")
    except RuntimeError as e:
        assert "surely-not-a-module-xyz" in str(e) and calls[0][-1] == "surely-not-a-module-xyz"
    out = REGISTRY["use_library"].fn(Ctx(cfg, None), "excel")
    assert "openpyxl" in out
    assert "pyloudnorm" in REGISTRY["use_library"].fn(Ctx(cfg, None), "no-such-purpose")


def test_team_never_uses_the_desktop_operator_and_survives_model_errors(cfg):
    plan = {"subtasks": [{"id": "s1", "agent": "researcher", "brief": "research", "needs": []},
                         {"id": "s2", "agent": "computer_operator", "role": "", "brief": "save the file", "needs": ["s1"]}]}
    llm = RoleLLM(plan)
    orig = llm.chat
    def chat(prompt, **k):
        if "REVIEWER" in (k.get("system") or "") or "FINAL answer" in (k.get("system") or ""):
            raise RuntimeError('Ollama 500: {"error":"prediction aborted, token repeat limit reached"}')
        return orig(prompt, **k)
    llm.chat = chat
    r = Assistant(cfg, llm).ask("research GPU prices, then compare benchmarks, and finally write a buying guide")
    assert r.agent == "team" and "## " in r.answer                         # review + synth failed -> safe defaults, still an answer
    t = orch.Team(Assistant(cfg, RoleLLM(plan)), "m")
    assert "computer_operator" not in t.agents()
    assert orch.valid_plan(plan, t.agents(), "x")[1]["agent"] == "new"     # mapped to an ad-hoc specialist, not the desktop agent


def test_llm_retries_token_repeat_error_with_anti_repeat_settings(cfg):
    import httpx
    from workbench.llm import Ollama
    bodies = []
    def handler(req):
        bodies.append(json.loads(req.content))
        if len(bodies) == 1:
            return httpx.Response(500, json={"error": "prediction aborted, token repeat limit reached"})
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "ok"}})
    o = Ollama(cfg, httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x"))
    assert o.chat("hi", model="m") == "ok" and bodies[1]["options"]["repeat_penalty"] == 1.25


def test_save_only_subtask_is_folded_into_the_writer():
    plan = {"subtasks": [{"id": "s1", "agent": "researcher", "title": "research", "brief": "find mice", "needs": []},
                         {"id": "s2", "agent": "writer", "title": "write guide", "brief": "write it", "needs": ["s1"]},
                         {"id": "s3", "agent": "writer", "title": "Save as a markdown file", "brief": "exports/mouse_guide.md", "needs": ["s2"]}]}
    subs = orch.valid_plan(plan, {"researcher": 1, "writer": 1}, "t")
    assert [s["id"] for s in subs] == ["s1", "s2"] and "SAVE it yourself" in subs[1]["brief"] and "mouse_guide.md" in subs[1]["brief"]
    assert "research(question) FIRST" in orch.ENGINEER and "not found" in orch.ENGINEER and "6-8" in orch.REVIEWER


def test_few_shot_examples_reach_the_agent_and_name_real_tools(cfg):
    from workbench.agents.loop import build_system, examples_for
    from workbench.agents.spec import AgentStore
    from workbench.tools import REGISTRY
    import re as _re
    specs = {s.name: s for s in AgentStore(cfg).list_active()}
    for name in ("shorts_editor", "researcher", "computer_operator", "writer", "generalist"):
        ex = examples_for(name)
        assert ex, name
        assert "EXAMPLES of correct runs" in build_system(specs[name], "", None)
        for tool in _re.findall(r"call (\w+)\(", ex):                 # every example uses a real tool the agent really has
            assert tool in REGISTRY, (name, tool)
            assert tool in ToolBox_expand(specs[name].tools), (name, tool)


def ToolBox_expand(tools):
    from workbench.tools.base import ToolBox
    return ToolBox.expand(tools)


def test_prompt_plus_tools_fit_the_small_context(cfg):
    """Measured in v0.31: several agents needed 6-7.5k tokens of instructions + tools, more than num_ctx 6144, so the model
    silently lost the start of its instructions. Keep every agent well under it (~4.5k), leaving room for the task + results."""
    import json as _json
    from workbench.agents.loop import build_system
    from workbench.agents.spec import AgentStore
    from workbench.tools import Ctx as _Ctx
    from workbench.tools.base import ToolBox
    from workbench import skillpacks
    tb = ToolBox(_Ctx(cfg, None))
    tasks = ["edit this video into a short with captions", "research best laptops under 150000 PKR and write a guide",
             "notepad kholo aur likho hello", "fix this python bug in my code", "write a linkedin post about my project"]
    for s in AgentStore(cfg).list_active():
        for t in tasks:
            system = build_system(s, "", None, skillpacks.brief_for(cfg, t))
            tools = tb.schemas(s.tools, t, system[-2600:])
            tokens = (len(system) + len(_json.dumps(tools))) / 3.5
            assert tokens < 4500, (s.name, t, int(tokens), len(tools))
            assert len(tools) <= 22, (s.name, len(tools))


def test_triggers_are_not_cut_at_20_and_stories_route_right(cfg):
    from workbench.agents.spec import AgentStore
    from workbench.router import pick_agent
    specs = AgentStore(cfg).list_active()
    ed = next(s for s in specs if s.name == "shorts_editor")
    assert len(ed.triggers) > 20 and "montage" in ed.triggers                     # the old cap silently dropped these
    route = lambda t: pick_agent(t, specs, None)[0].name
    assert route("ek AI story banao, animated, 3 parts") == "shorts_editor"
    assert route("write a short story about a cat") == "writer" and route("ek kahani likho bachon ke liye") == "writer"
    assert route("valorant gameplay highlights banao kills only") == "shorts_editor"
