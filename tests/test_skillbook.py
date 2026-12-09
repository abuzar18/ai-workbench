"""Self-built skills: the model designs a plan from fixed actions, it runs, gets saved, then matches instantly (no model)."""
import json
from workbench import skillbook, dispatch, jobs, access
from workbench.tools import REGISTRY, Ctx
from tests.conftest import FakeLLM

PLAN = {"can": True, "name": "next_song", "reply": "Agla gaana laga diya.",
        "phrases": ["next track please", "अगला ट्रैक", "agla track lagao"],
        "steps": [{"action": "media_key", "args": {"action": "next"}}]}


def _fake_media(monkeypatch):
    pressed = []
    monkeypatch.setitem(REGISTRY, "media_key", type("T", (), {"fn": staticmethod(lambda ctx, action, times=1: pressed.append(action) or "ok")})())
    return pressed


def test_build_run_save_then_instant_without_model(cfg, monkeypatch):
    pressed = _fake_media(monkeypatch)
    llm = FakeLLM([json.dumps(PLAN)])
    assert skillbook.build_and_run(cfg, "track badlo yaar", llm=llm) == "Agla gaana laga diya."
    assert pressed == ["next"] and skillbook.load(cfg)[0]["phrases"][0] == "track badlo yaar"
    # next time: matched from the book, no model at all (FakeLLM has no replies left -> would crash)
    r = dispatch.dispatch(cfg, "Track badlo yaar!")
    assert r["reply"] == "Agla gaana laga diya." and pressed == ["next", "next"]
    assert jobs.read_job(cfg, r["id"])["used_model"].startswith("skill")
    assert skillbook.match(cfg, "agla track lagao")["name"] == "next_song"           # paraphrase from the model
    assert skillbook.match(cfg, "write my assignment intro") is None


def test_invalid_or_unsafe_plans_are_rejected(cfg, monkeypatch):
    _fake_media(monkeypatch)
    bad = [{"can": True, "steps": [{"action": "run_shell", "args": {"cmd": "del *"}}], "phrases": ["x"]},
           {"can": True, "steps": [], "phrases": ["x"]}, {"can": False}, "not json"]
    for b in bad:
        assert skillbook.build_and_run(cfg, "music band karo yaar", llm=FakeLLM([b if isinstance(b, str) else json.dumps(b)])) is None
    assert skillbook.load(cfg) == []
    assert skillbook.valid_steps([{"action": "open_uri", "args": {"uri": "spotify:collection:tracks"}}])
    try:
        skillbook.run_steps(cfg, [{"action": "open_uri", "args": {"uri": "file:///c:/windows/system32/cmd.exe"}}])
        raise AssertionError("must refuse")
    except ValueError:
        pass


def test_failing_skill_is_not_saved_and_learned_one_is_dropped_after_3_fails(cfg, monkeypatch):
    def boom(ctx, action, times=1):
        raise OSError("no media keys")
    monkeypatch.setitem(REGISTRY, "media_key", type("T", (), {"fn": staticmethod(boom)})())
    assert skillbook.build_and_run(cfg, "gaana agay karo", llm=FakeLLM([json.dumps(PLAN)])) is None
    assert skillbook.load(cfg) == []                                                  # did not work -> not saved as working
    skillbook.save_skill(cfg, "next_song", ["gaana agay karo"], PLAN["steps"], tested=False)
    for _ in range(3):
        assert skillbook.run_learned(cfg, "gaana agay karo") is None
    assert skillbook.load(cfg) == []


def test_failed_task_designs_a_skill_for_next_time(cfg, monkeypatch):
    monkeypatch.setattr(skillbook, "_llm", lambda c: FakeLLM([json.dumps(PLAN)]))
    jid = jobs.submit(cfg, "liked wala gaana agay karo", spawn=False)
    class Boom:
        def ask(self, *a, **k):
            raise RuntimeError("agent got lost")
    assert jobs.run_job(cfg, jid, assistant=Boom())["status"] == "failed"
    sk = skillbook.load(cfg)
    assert sk and sk[0]["tested"] is False and "liked wala gaana agay karo" in sk[0]["phrases"]


def test_chat_and_long_tasks_never_trigger_building(cfg):
    for t in ("how are you?", "kya haal hai", "write a 500 word essay on climate change for my assignment please now",
              "review my linkedin profile and tell me what is missing"):
        assert not skillbook.looks_like_command(t) or skillbook.build_and_run(cfg, t, llm=FakeLLM([json.dumps({"can": False})])) is None
    assert skillbook.looks_like_command("bluetooth on karo") and skillbook.looks_like_command("गाना बंद करो")


def test_permissions_off_means_no_building(cfg, monkeypatch):
    _fake_media(monkeypatch)
    access.save(cfg, perms={**access.load(cfg)["perms"], "control": False})
    assert skillbook.build_and_run(cfg, "track badlo yaar", llm=FakeLLM([json.dumps(PLAN)])) is None


def test_agent_tools_save_list_forget(cfg):
    ctx = Ctx(cfg, FakeLLM())
    out = REGISTRY["save_skill"].fn(ctx, "bt_settings", ["bluetooth settings kholo", "open bluetooth settings"],
                                    json.dumps([{"action": "open_uri", "args": {"uri": "ms-settings:bluetooth"}}]), "Bluetooth settings khol di.")
    assert "saved skill 'bt_settings'" in out and "bluetooth settings kholo" in REGISTRY["list_skills"].fn(ctx)
    assert "forgot" in REGISTRY["forget_skill"].fn(ctx, "bt_settings") and skillbook.load(cfg) == []


def test_save_skill_accepts_messy_steps_from_the_model(cfg):
    from workbench.tools.skilltools import parse_steps
    good = [{"action": "media_key", "args": {"action": "next"}}]
    assert parse_steps('[{"action": "media_key", "args": {"action": "next"}}] these are the steps') == good   # 'Extra data' in the real run
    assert parse_steps({"steps": good}) == good and parse_steps(good[0]) == good and parse_steps(good) == good
    out = REGISTRY["save_skill"].fn(Ctx(cfg, FakeLLM()), "next_track", ["agla track"], 'steps: [{"action": "media_key", "args": {"action": "next"}}]')
    assert "saved skill 'next_track'" in out
