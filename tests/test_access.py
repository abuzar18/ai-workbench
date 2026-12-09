import pytest
from workbench import access, dispatch as D
from workbench.tools import screen
from workbench.tools.base import Ctx
from tests.conftest import FakeLLM


def test_access_file_roundtrip(cfg):
    assert access.load(cfg)["screens"] == "all" and access.load(cfg)["camera"] is True and access.load(cfg)["perms"]["control"]
    assert access.save(cfg, [2, 2, 1])["screens"] == [1, 2]
    assert access.allowed(cfg, 3) == [1, 2] and access.save(cfg, [])["screens"] == "none"
    assert access.allowed(cfg, 2) == [] and access.describe(cfg) == "no screens"
    access.save(cfg, [2]); assert access.allowed(cfg, 2) == [2] and access.allowed(cfg, 1) == []


def test_none_blocks_every_screen_tool(cfg):
    ctx = Ctx(cfg, FakeLLM())
    access.save(cfg, "none")
    for call in (lambda: screen.look_at_screen(ctx, "x"), lambda: screen.list_windows(ctx), lambda: screen.type_text(ctx, "hi")):
        with pytest.raises(PermissionError, match="OFF"):
            call()


def test_rect_restriction(cfg, monkeypatch):
    monkeypatch.setattr(access, "monitor_rects", lambda: [{"left": 0, "top": 0, "width": 1920, "height": 1080},
                                                          {"left": 1920, "top": 0, "width": 1920, "height": 1080}])
    access.save(cfg, [2])
    screen._refresh_access(cfg)
    assert screen._rect_ok(2000, 100, 3000, 900) and not screen._rect_ok(100, 100, 900, 900) and screen._rect_ok(-32000, -32000, -31000, -31000)
    access.save(cfg, "all"); screen._refresh_access(cfg)
    assert screen._rect_ok(100, 100, 900, 900)


def test_action_requests_go_to_the_operator(cfg, monkeypatch):
    from workbench import jobs
    orig = jobs.submit
    monkeypatch.setattr(jobs, "submit", lambda c, t, **kw: orig(c, t, **{**kw, "spawn": False}))
    assert D.looks_like_action("okay change my status open to hiding", "Feed | LinkedIn - Chrome")
    assert not D.looks_like_action("what is the capital of France", "Feed | LinkedIn - Chrome")
    r = D.dispatch(cfg, "okay change my status open to hiding", via_voice=True, context="Feed | LinkedIn - Chrome")
    j = jobs.read_job(cfg, r["id"])
    assert j["agent"] == "computer_operator" and not r["reply"]


def test_operator_uses_built_skills_but_stays_off_the_web():
    import yaml, pathlib
    d = yaml.safe_load(pathlib.Path("agents/active/computer_operator.yaml").read_text(encoding="utf-8"))
    assert "custom:*" in d["tools"] and "create_tool" not in d["tools"] and "web_search" not in d["tools"] and d["require_tool"] is True and "NEVER refuse" in d["system_prompt"]


def test_unshared_screen_error_ends_the_task_cleanly(cfg):
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from workbench.tools import ToolBox
    access.save(cfg, "none")
    spec = AgentStore(cfg).get("computer_operator")
    llm = FakeLLM([{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "look_at_screen", "arguments": {"question": "x"}}}]}])
    ans, steps = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "what's on screen", model="qwen3:8b", system="x")
    assert len(steps) == 1 and "did not allow" in ans and "[ACCESS-DENIED]" in steps[0]["result"]


def test_camera_toggle_and_tools(cfg, monkeypatch):
    import sys, types
    from workbench.tools import camera
    assert access.camera_allowed(cfg) and access.load(cfg)["camera"] is True
    access.save(cfg, camera=False)
    assert access.load(cfg)["screens"] == "all" and access.load(cfg)["camera"] is False
    ctx = Ctx(cfg, FakeLLM())
    with pytest.raises(PermissionError, match="Camera access is OFF"):
        camera.look_through_camera(ctx, "what do you see")
    access.save(cfg, camera=True)

    class Cap:
        def __init__(s, *a): pass
        def isOpened(s): return True
        def read(s): return True, b"frame"
        def release(s): pass
    fake = types.SimpleNamespace(VideoCapture=Cap, CAP_DSHOW=700, imwrite=lambda p, f: open(p, "wb").write(b"jpg") and None or True)
    monkeypatch.setitem(sys.modules, "cv2", fake)
    out = camera.look_through_camera(ctx, "what am I holding?")
    assert "a screenshot of a profile" in out and "CAMERA IMAGE" in out
    assert "photo saved as" in camera.take_photo(ctx, "me") and ctx.outputs and ctx.outputs[-1].endswith("me.jpg")


def test_prompt_of_a_stopped_task_disappears(cfg, monkeypatch):
    import threading, time
    from workbench import jobs
    jid = jobs.submit(cfg, "post a comment", spawn=False)
    jobs._update(cfg, jid, status="running")
    monkeypatch.setenv("WB_JOB_ID", jid)
    t = threading.Thread(target=lambda: access.ask(cfg, "camera", timeout=3))
    t.start(); time.sleep(0.8)
    assert access.pending(cfg) and "post a comment" in access.pending(cfg)[0]["text"]
    jobs.stop(cfg, jid)
    assert access.pending(cfg) == []            # nobody is waiting any more, so nothing to ask
    t.join(5)
