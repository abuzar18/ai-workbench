import json
from workbench import dispatch as D, jobs
from workbench.llm import Ollama


def fake(monkeypatch, reply):
    monkeypatch.setattr(Ollama, "installed", lambda s: {"qwen3:8b", "qwen3.5:4b"})
    monkeypatch.setattr(Ollama, "chat", lambda s, p, **k: reply)


def test_chat_is_answered_instantly_and_stored(cfg, monkeypatch):
    fake(monkeypatch, json.dumps({"kind": "chat", "reply": "Hello! I'm here."}))
    r = D.dispatch(cfg, "hello there", via_voice=True)
    assert r["reply"] == "Hello! I'm here." and not r["ack"]
    j = jobs.read_job(cfg, r["id"])
    assert j["status"] == "done" and jobs.result(cfg, r["id"]) == "Hello! I'm here." and j["used_agent"] == "quick-reply"


def test_task_gets_ack_and_queued_job(cfg, monkeypatch):
    orig = jobs.submit
    monkeypatch.setattr(jobs, "submit", lambda c, t, **kw: orig(c, t, **{**kw, "spawn": False}))
    fake(monkeypatch, json.dumps({"kind": "task", "reply": ""}))
    r = D.dispatch(cfg, "open notepad and write hi", via_voice=True, lang="ur")
    assert r["ack"] and jobs.read_job(cfg, r["id"])["status"] == "queued" and r["ack"] in D.ACKS["ur"]


def test_garbage_or_error_means_task(cfg, monkeypatch):
    fake(monkeypatch, "not json at all")
    assert D.triage(cfg, "what is the bitcoin price", "en")[0] == "task"
    monkeypatch.setattr(Ollama, "chat", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert D.triage(cfg, "hi", "en")[0] == "task"


def test_no_quick_path_when_typed_busy_or_long(cfg, monkeypatch):
    orig = jobs.submit
    monkeypatch.setattr(jobs, "submit", lambda c, t, **kw: orig(c, t, **{**kw, "spawn": False}))
    called = []
    monkeypatch.setattr(D, "triage", lambda *a, **k: called.append(1) or ("chat", "x", ""))
    D.dispatch(cfg, "hello", via_voice=False)                       # typed: straight to a task
    assert not called
    for _ in range(cfg.jobs.parallel):                              # every run slot taken: no quick path
        j = jobs.submit(cfg, "busy", spawn=False); jobs._update(cfg, j, status="running", pid=__import__("os").getpid())
    called.clear()
    D.dispatch(cfg, "hello again", via_voice=True)
    assert not called


def test_long_text_skips_model(cfg, monkeypatch):
    fake(monkeypatch, json.dumps({"kind": "chat", "reply": "x"}))
    cfg.fast_lane.max_chars = 5
    assert D.triage(cfg, "this is longer than five", "en") == ("task", "", "")


def test_prune_and_busy(cfg):
    jid = jobs.submit(cfg, "old", spawn=False)
    assert not jobs.busy(cfg)                                       # a queued job does not take a slot; a free slot means "go"
    jobs._update(cfg, jid, status="done", finished=1.0)
    assert not jobs.busy(cfg) and jobs.prune(cfg, 30) == 1


def test_wake_word(cfg, monkeypatch):
    import sys
    from unittest.mock import MagicMock
    monkeypatch.setitem(sys.modules, "tkinter", MagicMock()); sys.modules.pop("workbench.overlay", None)
    from workbench import overlay
    cfg.voice.wake_word = "jarvis"
    o = overlay.Overlay(cfg)
    assert o._wake("Hey Jarvis, open notepad") == "open notepad"
    assert o._wake("Jarvis") is None and o._wake("talking to my friend") is None
    cfg.voice.wake_word = ""
    assert o._wake("anything") == "anything"


def test_translate_helpers(cfg, monkeypatch):
    from workbench import translate as T
    assert T.needs_translation("مرحبا") and not T.needs_translation("hello") and T.needs_translation("hello", "ur")
    monkeypatch.setattr(Ollama, "chat", lambda s, p, **k: json.dumps({"task": "hello", "answer": "how can I help"}))
    assert T.to_english(cfg, "مرحبا", "كيف", "ar") == {"task_en": "hello", "answer_en": "how can I help"}
    assert T.to_english(cfg, "hi", "ok", "en") == {}
    monkeypatch.setattr(Ollama, "chat", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    assert T.to_english(cfg, "مرحبا", "", "ar") == {}


def test_job_gets_translation_and_reap(cfg, monkeypatch):
    from workbench import translate as T
    jid = jobs.submit(cfg, "مرحبا", spawn=False, lang="ar")
    jobs._update(cfg, jid, status="running", pid=99999999)
    assert jobs.read_job(cfg, jid)["status"] == "failed"      # dead runner is detected on read
    jobs.reap(cfg)
    monkeypatch.setattr(T, "to_english", lambda *a, **k: {"task_en": "hello"})
    jobs.translate_quick(cfg, jid, "مرحبا", "", "ar")
    import time
    for _ in range(50):
        if jobs.read_job(cfg, jid).get("task_en"):
            break
        time.sleep(0.05)
    assert jobs.read_job(cfg, jid)["task_en"] == "hello"


def test_require_tool_nudge(cfg):
    from tests.conftest import FakeLLM
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from workbench.tools import ToolBox, Ctx
    spec = AgentStore(cfg).get("computer_operator")
    assert spec.require_tool
    llm = FakeLLM(["I can see your screen.",
                   {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "list_windows", "arguments": {}}}]},
                   "You have Chrome open."])
    ans, steps = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "what's on my screen", model="qwen3:8b", system="x")
    assert steps and ans == "You have Chrome open."


def test_forced_model_and_multi_model(cfg, monkeypatch):
    orig = jobs.submit
    monkeypatch.setattr(jobs, "submit", lambda c, t, **kw: orig(c, t, **{**kw, "spawn": False}))
    fake(monkeypatch, json.dumps({"kind": "task", "reply": ""}))
    r = D.dispatch(cfg, "summarise cats", via_voice=False, model="quality")
    assert jobs.read_job(cfg, r["id"])["model"] == "quality"
    r = D.dispatch(cfg, "compare answers", via_voice=True, models=["fast", "main", "bogus"])
    j = jobs.read_job(cfg, r["id"])
    assert j["models"] == ["fast", "main"]


def test_multi_model_job_runs_each_and_combines(cfg):
    from workbench.assistant import Assistant
    from tests.conftest import FakeLLM
    jid = jobs.submit(cfg, "explain recursion in one line", spawn=False, models=["fast", "main"])
    a = Assistant(cfg, FakeLLM(["answer from small", "answer from big"]))
    job = jobs.run_job(cfg, jid, assistant=a)
    res = jobs.result(cfg, jid)
    assert job["status"] == "done" and job["used_model"].startswith("multi: fast, main")
    assert "answer from small" in res and "answer from big" in res and "qwen3.5:4b" in res and "qwen3:8b" in res


def test_overlay_selection_persists(cfg, monkeypatch):
    import sys
    from unittest.mock import MagicMock
    monkeypatch.setitem(sys.modules, "tkinter", MagicMock()); sys.modules.pop("workbench.overlay", None)
    from workbench import overlay
    o = overlay.Overlay(cfg)
    assert o.selection() == (None, [])
    o.prefs.update(mode="fast"); o._save_prefs()
    assert overlay.Overlay(cfg).selection() == ("fast", [])
    o.prefs.update(mode="multi", multi=["fast", "quality"]); o._save_prefs()
    assert overlay.Overlay(cfg).selection() == (None, ["fast", "quality"])


def test_chat_mode_direct_light_reply(cfg, monkeypatch):
    from workbench import chat
    chat.reset()
    seen = []
    monkeypatch.setattr(Ollama, "installed", lambda s: {"qwen3.5:4b", "qwen3:8b"})
    monkeypatch.setattr(Ollama, "message", lambda s, msgs, **k: seen.append((msgs, k)) or {"content": "Hi! Doing great."})
    r = D.dispatch(cfg, "hello, how are you?", via_voice=True, model="chat")
    assert r["reply"] == "Hi! Doing great." and jobs.read_job(cfg, r["id"])["used_model"] == "qwen3.5:4b"
    assert seen[0][1]["model"] == "qwen3.5:4b" and not seen[0][1].get("tools")
    D.dispatch(cfg, "and you?", via_voice=True, model="chat")
    assert len(seen[1][0]) == 4 and seen[1][0][1]["content"] == "hello, how are you?"        # remembers the last turn
    monkeypatch.setattr(Ollama, "installed", lambda s: set())
    assert "ollama pull" in D.dispatch(cfg, "x", via_voice=False, model="chat")["reply"]


def test_language_fix_and_translation_off_by_default(cfg):
    from workbench.voice import fix_language
    assert fix_language("Do you see my LinkedIn?", "bn", 0.8) == "en"
    assert fix_language("میری سکرین پر کیا ہے", "ur", 0.9) == "ur"
    assert fix_language("hello", "en", 0.2) == "en"
    assert cfg.translate_english is False


def test_triage_also_routes_the_task(cfg, monkeypatch):
    orig = jobs.submit
    monkeypatch.setattr(jobs, "submit", lambda c, t, **kw: orig(c, t, **{**kw, "spawn": False}))
    fake(monkeypatch, json.dumps({"kind": "task", "reply": "", "agent": "psych_health"}))
    r = D.dispatch(cfg, "mujhe neend nahi aa rahi, kya karun", via_voice=True)          # no keyword match
    assert jobs.read_job(cfg, r["id"])["agent"] == "psych_health"
    fake(monkeypatch, json.dumps({"kind": "task", "reply": "", "agent": "nonsense"}))
    assert D.triage(cfg, "do something odd", "en")[2] == ""


def test_parallel_independent_tool_calls(cfg):
    import threading
    from tests.conftest import FakeLLM
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from workbench.tools import ToolBox, Ctx
    from workbench.tools.base import REGISTRY
    seen, gate = [], threading.Barrier(2, timeout=3)
    real = REGISTRY["list_files"].fn
    REGISTRY["list_files"].fn = lambda ctx, **k: (gate.wait(), seen.append(1), "ok")[2]      # both must run at the same moment
    try:
        spec = AgentStore(cfg).get("generalist")
        two = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "list_files", "arguments": {"path": "."}}},
                                                                  {"function": {"name": "list_files", "arguments": {"path": "x"}}}]}
        llm = FakeLLM([two, "done"])
        ans, steps = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "list two folders", model="qwen3:8b", system="x")
        assert ans == "done" and len(steps) == 2 and len(seen) == 2
    finally:
        REGISTRY["list_files"].fn = real


def test_tune_settings_and_apply(cfg, monkeypatch):
    from workbench import tune
    assert tune.settings(cfg) == {"OLLAMA_NUM_PARALLEL": str(cfg.jobs.parallel), "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}
    out = []
    assert tune.apply(cfg, say=out.append) is (os.name == "nt") if (os := __import__("os")) else None
