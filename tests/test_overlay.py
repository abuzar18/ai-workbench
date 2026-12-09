import sys
from unittest.mock import MagicMock
import pytest


@pytest.fixture
def ov(cfg, monkeypatch):
    monkeypatch.setitem(sys.modules, "tkinter", MagicMock())     # no display needed for the logic
    sys.modules.pop("workbench.overlay", None)
    import importlib
    overlay = importlib.import_module("workbench.overlay")     # NOT `from workbench import overlay`: that returns a stale copy (real tkinter) left on the package by an earlier import
    o = overlay.Overlay(cfg)
    o.root = MagicMock()
    return o, overlay


def test_context_note_and_submit(ov, monkeypatch):
    o, m = ov
    from workbench import jobs
    seen = {}
    monkeypatch.setattr(jobs, "submit", lambda cfg, text, **kw: seen.update(text=text, **kw) or "j1")
    o._handle("add a comment on this post", "en", "Post | LinkedIn - Google Chrome")
    assert seen["text"] == "add a comment on this post" and seen["via_voice"] and "LinkedIn" in seen["context"]
    assert "j1" in o.pending
    assert m.context_note("") == ""


def test_stop_word_stops_pending_jobs(ov, monkeypatch):
    o, _ = ov
    from workbench import jobs
    stopped = []
    monkeypatch.setattr(jobs, "stop", lambda cfg, jid: stopped.append(jid))
    o.pending = {"a": 1.0, "b": 2.0}
    o._handle("Stop!", "en", "")
    assert sorted(stopped) == ["a", "b"]


def test_done_job_shows_reply(ov, monkeypatch):
    o, _ = ov
    from workbench import jobs
    monkeypatch.setattr(jobs, "read_job", lambda cfg, jid: {"status": "done", "spoken": "", "lang": "en", "task": "x"})
    monkeypatch.setattr(jobs, "result", lambda cfg, jid: "Comment posted draft.")
    o.pending = {"j": 1.0}
    o._poll_jobs()
    assert o.pending == {} and o.ui.get_nowait()[2].startswith("Bot: Comment")


def test_every_widget_attribute_the_overlay_uses_is_created(ov):
    """Regression: the model/screen menus were referenced but never built, and mocked tkinter hid it."""
    import re, inspect
    o, m = ov
    class Var:
        def __init__(self, value=None): self.v = value
        def get(self): return self.v
        def set(self, v): self.v = v
    m.tk.StringVar = m.tk.BooleanVar = Var
    o._build()
    from pathlib import Path
    src = Path(m.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r"self\.(mb|sb|mode_var|multi_vars|scr_vars|cam_var|obs_var|info|mm|sm|status|heard|reply|mic|meter|bar)\b", src))
    missing = [a for a in used if not hasattr(o, a)]
    assert not missing, f"used but never created: {missing}"
    o._mode_changed(); o._sync_screens(); o._screens_ticked()          # these ran against missing attributes before


def test_overlay_state_is_written_into_labels_and_status_line(ov):
    from workbench import access
    o, m = ov
    class Var:
        def __init__(self, value=None): self.v = value
        def get(self): return self.v
        def set(self, v): self.v = v
    m.tk.StringVar = m.tk.BooleanVar = Var
    o._build()
    access.save(o.cfg, screens=[2], camera=False)
    o._rebuild_menus()
    labels = [c.kwargs.get("label", "") for c in o.sm.add_command.call_args_list]
    assert any("\u2610 Screen 1" in l and "not shared" in l for l in labels)
    assert any("\u2611 Screen 2" in l and "(shared)" in l for l in labels) or o.scr_vars  # 2nd screen only exists with 2 monitors
    assert any("Camera blocked" in l for l in labels)
    text = o.info.config.call_args.kwargs["text"]
    assert "Screens:" in text and "camera off" in text and "learning off" in text and "Model:" in text


def test_stop_button_stops_everything_and_kills_speech(ov):
    from workbench import jobs
    o, m = ov
    a, b = jobs.submit(o.cfg, "one", spawn=False), jobs.submit(o.cfg, "two", spawn=False)       # b is not even in this overlay's pending list
    o.pending[a] = 0
    class P:
        killed = False
        def poll(self): return None
        def kill(self): P.killed = True
    o.say_proc = P()
    o._stop_all()
    assert jobs.read_job(o.cfg, a)["status"] == "stopped" and jobs.read_job(o.cfg, b)["status"] == "stopped"
    assert P.killed and not o.pending


def test_voice_stop_word_and_yes_no_answer_permission_prompt(ov, monkeypatch):
    from workbench import access, jobs
    import threading, time
    o, m = ov
    o.cfg.voice.wake_word = ""
    monkeypatch.setattr(o, "_wake", lambda t: t)
    jid = jobs.submit(o.cfg, "x", spawn=False)
    o._handle("stop", "en", "")
    assert jobs.read_job(o.cfg, jid)["status"] == "stopped"
    res = {}
    t = threading.Thread(target=lambda: res.update(ok=access.ask(o.cfg, "camera", timeout=10)))
    t.start(); time.sleep(0.6)
    o.req_id = access.pending(o.cfg)[0]["id"]
    o._handle("yes", "en", "")
    t.join(5)
    assert res["ok"] is True and access.load(o.cfg)["camera"] is True


def test_badge_states_logic(cfg):
    from workbench import access, badges
    access.save(cfg, [2])
    assert badges.states(cfg, 3, False) == {1: "off", 2: "on", 3: "off"}
    assert badges.states(cfg, 3, True) == {1: "off", 2: "work", 3: "off"}
    access.save(cfg, "all")
    assert set(badges.states(cfg, 2, False).values()) == {"on"}
