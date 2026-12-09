import json
import pytest
from workbench.agents.factory import propose_agent, propose_improvement
from workbench.agents.memory import Lessons
from workbench.agents.spec import AgentStore
from workbench.assistant import Assistant
from workbench import humanize
from workbench.router import pick_agent, pick_model
from workbench.tools import Ctx, ToolBox
from workbench.tools.media import segments_to_srt
from workbench.tools.web import check_url
from tests.conftest import FakeLLM


def test_all_builtin_agents_load_and_use_real_tools(cfg):
    from workbench.tools import REGISTRY
    specs = AgentStore(cfg).list_active()
    assert len(specs) >= 9
    for s in specs:
        assert set(s.tools) - {"custom:*"} <= set(REGISTRY), (s.name, set(s.tools) - set(REGISTRY))


def test_safe_path_blocks_escape(cfg):
    ctx = Ctx(cfg, FakeLLM())
    ctx.safe_path("ok/file.txt")
    for bad in ("../x", "/etc/passwd", "a/../../x"):
        with pytest.raises(ValueError):
            ctx.safe_path(bad)


def test_toolbox_allowlist_and_errors(cfg):
    tb = ToolBox(Ctx(cfg, FakeLLM()))
    assert "wrote" in tb.call("write_file", {"path": "a.txt", "content": "hi"}, ["write_file"])
    assert "not available" in tb.call("fetch_url", {"url": "http://x"}, ["write_file"])
    assert tb.call("read_file", {"path": "../secret"}, ["read_file"]).startswith("ERROR")
    assert tb.call("read_file", {"wrong": 1}, ["read_file"]).startswith("ERROR")


def test_url_guard():
    for bad in ("http://127.0.0.1/", "http://localhost:11434/", "ftp://example.com", "http://192.168.1.5/"):
        with pytest.raises(ValueError):
            check_url(bad)


def test_router_agent_and_model_choice(cfg):
    specs = AgentStore(cfg).list_active()
    assert pick_agent("fix this python bug", specs)[0].name == "coder"
    assert pick_agent("make a short from this video clip", specs)[0].name == "shorts_editor"
    spec, matched, _ = pick_agent("hello there", specs)
    assert spec.name == "generalist" and not matched
    coder = next(s for s in specs if s.name == "coder")
    assert pick_model(cfg, coder, "x", {"qwen3:8b"}, allow_slow=False)[1] == "qwen3:8b"
    # main missing -> falls back to fast
    assert pick_model(cfg, coder, "x", {"qwen3.5:4b"}, allow_slow=False)[1] == "qwen3.5:4b"
    # hard task only escalates with allow_slow and when installed
    hard = "design a system architecture " * 5
    assert pick_model(cfg, coder, hard, {"qwen3:8b", "qwen3.8:27b"}, allow_slow=False)[1] == "qwen3:8b"
    assert pick_model(cfg, coder, hard, {"qwen3:8b", "qwen3.8:27b"}, allow_slow=True)[1] == "qwen3.8:27b"
    assert pick_model(cfg, coder, "x", set(), allow_slow=False)[1] is None


def test_agent_loop_calls_tool_then_answers(cfg):
    call = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "write_file", "arguments": {"path": "note.txt", "content": "hello"}}}]}
    llm = FakeLLM([call, "Saved your note in note.txt."])
    r = Assistant(cfg, llm).ask("write a note file saying hello")
    assert r.agent == "writer" and r.model == cfg.models.fast.name       # speed profile: small model by default
    assert (cfg.root / "data/workspace/note.txt").read_text() == "hello"
    assert r.steps[0]["tool"] == "write_file" and "Saved" in r.answer
    assert llm.calls[0]["tools"][:4] == ["write_file", "read_file", "lint_text", "humanize_text"]   # the writer's core tools first


def test_loop_stops_at_step_limit(cfg):
    call = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "list_files", "arguments": {}}}]}
    cfg.agents.max_steps = 2
    llm = FakeLLM([call, call, "best effort answer"])
    r = Assistant(cfg, llm).ask("hello there", agent="generalist")
    assert r.answer == "best effort answer"


def test_humanize_lint_and_safe_rewrite(cfg):
    txt = "In today's world \u2014 we delve into 3 ideas! It's not a tool, it's a revolution!"
    kinds = {i.kind for i in humanize.lint(txt)}
    assert {"dash", "phrase", "contrast", "exclaim"} <= kinds
    good = FakeLLM(["We look at 3 ideas. This is a real shift, not a gadget."])
    out, _ = humanize.polish(good, cfg, txt)
    assert "\u2014" not in out and "3" in out
    bad = FakeLLM(["We look at 5 ideas."])  # changes a number -> must be rejected
    out2, _ = humanize.polish(bad, cfg, txt)
    assert "5 ideas" not in out2 and "\u2014" not in out2  # dash still fixed deterministically


def test_factory_propose_approve_and_backup(cfg):
    store = AgentStore(cfg)
    spec_json = json.dumps({"name": "tax-helper", "description": "Pakistan freelancer tax basics",
        "triggers": ["tax", "ntn", "filer"], "system_prompt": "You explain tax rules for freelancers. " * 4,
        "tools": ["web_search", "made_up_tool"], "model_tier": "main", "human_voice": False})
    spec = propose_agent(FakeLLM([spec_json]), cfg, store, "tax expert", "qwen3:8b")
    assert spec.tools == ["web_search"] and "dropped unknown tools" in spec.notes
    assert [s.name for s in store.list_proposed()] == ["tax-helper"]
    assert "tax-helper" not in [s.name for s in store.list_active()]   # not active until approved
    store.approve("tax-helper")
    assert "tax-helper" in [s.name for s in store.list_active()] and not store.list_proposed()

    asst = Assistant(cfg, FakeLLM())
    run = asst.runs.new_id()
    asst.runs.save({"id": run, "task": "t", "agent": "tax-helper", "rating": None, "note": ""})
    asst.feedback(run, 2, "cite the official FBR page")
    assert "avoid: cite the official FBR page" in Lessons(cfg).get("tax-helper")
    new_json = json.dumps({"system_prompt": "You explain tax rules for freelancers and always cite the official FBR page. " * 2,
                           "change_summary": "always cite FBR"})
    imp = propose_improvement(FakeLLM([new_json]), cfg, store, "tax-helper", "qwen3:8b")
    assert imp.replaces == "tax-helper"
    store.approve("tax-helper")
    assert "FBR" in store.get("tax-helper").system_prompt
    assert len(list(store.history.glob("tax-helper.*.yaml"))) == 1     # old version backed up


def test_invalid_agent_rejected(cfg):
    bad = json.dumps({"name": "Bad Name!", "description": "x", "system_prompt": "y" * 80})
    with pytest.raises(Exception):
        propose_agent(FakeLLM([bad]), cfg, AgentStore(cfg), "x", "qwen3:8b")


def test_srt():
    s = segments_to_srt([{"start": 0.0, "end": 2.5, "text": "salam"}])
    assert "00:00:00,000 --> 00:00:02,500" in s and "salam" in s


def test_loop_breaks_out_of_repeated_failures(cfg):
    call = {"role": "assistant", "content": "", "tool_calls": [
        {"function": {"name": "read_file", "arguments": {"path": "missing.txt"}}}]}
    llm = FakeLLM([call] * 10)
    cfg.agents.max_steps = 20
    r = Assistant(cfg, llm).ask("hello there", agent="generalist")
    assert "stuck repeating" in r.answer
    assert len(r.steps) == 4                               # 2 real tries, 1 STOP warning, then abort
    assert r.steps[2]["result"].startswith("STOP")
