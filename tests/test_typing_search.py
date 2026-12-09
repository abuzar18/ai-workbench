from pathlib import Path
import os
import json
import sys
import types
import pytest
from workbench.tools import screen, web, Ctx, ToolBox
from workbench.agents.loop import run_agent
from workbench.agents.spec import AgentStore
from tests.conftest import FakeLLM


def test_agent_that_asks_what_to_type_is_pushed_to_just_do_it(cfg):
    spec = AgentStore(cfg).get("computer_operator")
    call = lambda n, a: {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}}]}
    llm = FakeLLM([call("list_windows", {}), "Notepad is open. What text do you want me to type?",     # gives up and asks
                   call("list_windows", {}), "Typed a short letter in Notepad."])
    seen = []
    ans, steps = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "open notepad and type some letter", model="m", system="x", on_step=seen.append)
    assert ans == "Typed a short letter in Notepad." and len(steps) == 2


def test_type_falls_back_to_paste_when_app_has_no_background_text(cfg, monkeypatch):
    log = []
    class El:
        def click_input(self): log.append("click")
    monkeypatch.setattr(screen, "_guard", lambda *a, **k: None)
    monkeypatch.setattr(screen, "_find", lambda *a, **k: El())
    monkeypatch.setattr(screen, "_set_text", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no value pattern")))
    monkeypatch.setattr(screen, "_win", lambda t: types.SimpleNamespace(set_focus=lambda: log.append("focus")))
    monkeypatch.setattr(screen, "_paste", lambda t: log.append("paste:" + t))
    out = screen.type_in_window(Ctx(cfg, FakeLLM()), "Notepad", "Dear Sara,")
    assert log == ["focus", "click", "paste:Dear Sara,"] and "typed 10 chars" in out


def test_missing_text_area_is_a_clear_error(cfg, monkeypatch):
    monkeypatch.setattr(screen, "_guard", lambda *a, **k: None)
    monkeypatch.setattr(screen, "_find", lambda *a, **k: None)
    with pytest.raises(LookupError, match="no text area"):
        screen.type_in_window(Ctx(cfg, FakeLLM()), "Notepad", "x")


def test_web_search_survives_a_failing_engine(cfg, monkeypatch):
    tried = []
    class DDGS:
        def __init__(self, **k): pass
        def text(self, q, max_results=5, backend="auto"):
            tried.append(backend)
            if backend in ("auto", "duckduckgo"):
                raise RuntimeError("No results found.")
            return [{"title": "Dragons", "href": "https://example.com/d", "body": "how to train"}]
    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=DDGS))
    out = web.web_search(Ctx(cfg, FakeLLM()), "how I can train my dragon")
    assert "Dragons" in out and set(tried) >= {"duckduckgo", "brave", "startpage", "yahoo", "mojeek"}   # all engines asked in parallel
    assert "bing" not in tried and "auto" not in tried                                                   # not in this ddgs version
    class Dead(DDGS):
        def text(self, *a, **k): raise RuntimeError("blocked")
    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=Dead))
    assert "no results from any search engine" in web.web_search(Ctx(cfg, FakeLLM()), "x")


def test_overlay_drag_without_press_does_not_crash(monkeypatch):
    from unittest.mock import MagicMock
    monkeypatch.setitem(sys.modules, "tkinter", MagicMock())
    sys.modules.pop("workbench.overlay", None)
    from workbench import overlay
    class Root:
        def __init__(s): s.g = None
        def winfo_x(s): return 10
        def winfo_y(s): return 20
        def geometry(s, v): s.g = v
    o = overlay.Overlay.__new__(overlay.Overlay)
    o.root = Root()
    e = types.SimpleNamespace(x_root=100, y_root=100)
    o._drag(e)
    assert o.root.g == "+10+20"


def test_hallucinated_and_unsure_segments_are_dropped():
    from workbench import voice
    ok = {"text": "play music on spotify", "nsp": 0.01, "lp": -0.2}
    assert voice.keep_segment(ok)
    assert not voice.keep_segment({"text": "Thanks for watching!", "nsp": 0.0, "lp": -0.1})
    assert not voice.keep_segment({"text": "blah", "nsp": 0.9, "lp": -0.9})
    assert not voice.keep_segment({"text": "mumble", "nsp": 0.1, "lp": -1.6})


def test_segmenter_ignores_quiet_noise_and_short_blips():
    from workbench.listener import Segmenter
    import array
    def blk(amp):
        return array.array("h", [amp] * 1600).tobytes()
    got = []
    s = Segmenter(got.append, pause_s=0.3, min_voiced_s=0.6, min_level=0.02)
    for _ in range(10): s.feed(blk(400))          # ~0.012 level: room noise
    for _ in range(5): s.feed(blk(0))
    assert not got
    for _ in range(3): s.feed(blk(8000))          # 0.3 s blip
    for _ in range(5): s.feed(blk(0))
    assert not got
    for _ in range(8): s.feed(blk(8000))          # real speech
    for _ in range(5): s.feed(blk(0))
    assert len(got) == 1


def test_tts_falls_back_to_sapi_and_logs(cfg, monkeypatch):
    from workbench import voice
    monkeypatch.setitem(sys.modules, "pyttsx3", None)          # import fails
    said = []
    monkeypatch.setattr(voice, "_speak_sapi", lambda t, r=175: said.append(t))
    voice.speak(cfg, "hello **there**")
    assert said == ["hello there"]
    monkeypatch.setattr(voice, "_speak_sapi", lambda t, r=175: (_ for _ in ()).throw(RuntimeError("no powershell")))
    with pytest.raises(RuntimeError):
        voice.speak(cfg, "x")
    assert "ALL TTS FAILED" in (cfg.root / "data" / "say.log").read_text()


def test_open_app_waits_for_window_and_reports_title(cfg, monkeypatch):
    monkeypatch.setattr(screen, "_guard", lambda *a, **k: None)
    launched = []
    monkeypatch.setattr(screen, "_launch", lambda t, bg=False: launched.append((t, bg)))
    monkeypatch.setattr(screen, "_wait_window", lambda w, t=15.0: "Spotify Free")
    monkeypatch.setattr(screen.os, "startfile", lambda x, *a, **k: None, raising=False)
    monkeypatch.setattr(screen, "_foreground", lambda: 111)                      # the user's assignment window
    stole = []
    monkeypatch.setattr(screen, "keep_user_focus", lambda prev, word, timeout=8.0: stole.append((prev, word)) or True)
    out = screen.open_app(Ctx(cfg, FakeLLM()), "Spotify")
    assert launched == [("spotify:", True)] and stole == [(111, "spotify")] and "BACKGROUND" in out and "Spotify Free" in out
    launched.clear(); stole.clear()
    out = screen.open_app(Ctx(cfg, FakeLLM()), "Spotify", background=False)
    assert launched == [("spotify:", False)] and not stole and "ready" in out


def test_background_click_math_and_tools_registered():
    from workbench.tools import background as bg, REGISTRY
    import yaml
    assert bg.map_point((100, 50, 900, 650), 0.5, 200, 100) == (500, 250)
    assert bg.make_lparam(300, 20) == (20 << 16) | 300
    assert bg._utf16("ا") == [0x0627] and len(bg._utf16("\U0001F600")) == 2
    spec = yaml.safe_load(open("agents/active/computer_operator.yaml", encoding="utf-8"))
    for t in ("win_look", "win_click", "win_type", "win_key", "win_scroll"):
        assert t in REGISTRY and t in spec["tools"]
    from workbench.tools.base import SCREEN_TOOLS, ACT_TOOLS
    assert not SCREEN_TOOLS & {"win_click", "win_type", "win_look"}      # no desktop lock: runs beside the user
    assert {"win_click", "win_type"} <= ACT_TOOLS


def test_win_click_requires_a_look_first(cfg, monkeypatch):
    from workbench.tools import background as bg
    monkeypatch.setattr(bg, "_find_hwnd", lambda c, w: (42, "Spotify"))
    with pytest.raises(ValueError, match="win_look"):
        bg.win_click(Ctx(cfg, FakeLLM()), "Spotify", 10, 10)
    ctx = Ctx(cfg, FakeLLM())
    ctx.winshot = {"hwnd": 42, "rect": (0, 0, 800, 600), "scale": 1.0, "w": 800, "h": 600}
    sent = []
    monkeypatch.setattr(bg, "_post_click", lambda h, x, y, **k: sent.append((h, x, y)))
    assert "background" in bg.win_click(ctx, "Spotify", 100, 50) and sent == [(42, 100, 50)]


def test_selftest_runs_and_reports_without_crashing(cfg, monkeypatch):
    from workbench import selftest
    monkeypatch.setattr(selftest, "CHECKS", [("ok", False, lambda c: "fine"), ("bad", False, lambda c: 1 / 0), ("win", True, lambda c: "x")])
    monkeypatch.setattr(selftest, "WIN", False)
    rows = selftest.run(cfg)
    assert [r[1] for r in rows] == ["PASS", "FAIL", "SKIP"] and "ZeroDivisionError" in rows[1][2]
    assert selftest.main(cfg) == 1 and (cfg.root / "data" / "selftest.txt").exists()


def test_recent_context_gives_followups_something_to_refer_to(cfg):
    from workbench import jobs
    jobs.submit_done(cfg, "open notepad and type a letter", "Typed a letter in Notepad.")
    jobs.submit_done(cfg, "how is the weather", "Sunny.")
    ctx = jobs.recent_context(cfg)
    assert "User: open notepad and type a letter" in ctx and "Assistant: Sunny." in ctx
    assert ctx.index("notepad") < ctx.index("weather")            # oldest first
    jid = jobs.submit_done(cfg, "did you type?", "Yes.")
    assert "did you type" not in jobs.recent_context(cfg, exclude=jid)


def test_hide_console_patch_adds_no_window_flag(monkeypatch):
    import subprocess
    from workbench import runtime
    monkeypatch.setattr(runtime.os, "name", "nt")
    seen = {}
    class P:
        _wb_hidden = False
        def __init__(self, *a, **kw): seen.update(kw)
    monkeypatch.setattr(subprocess, "Popen", P)
    monkeypatch.setattr(subprocess, "STARTUPINFO", type("SI", (), {"dwFlags": 0}), raising=False)
    monkeypatch.setattr(subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    runtime.hide_console_windows()
    subprocess.Popen(["x"])
    assert seen["creationflags"] & 0x08000000


def test_win_scan_reads_every_page_and_stops_at_the_end(cfg, monkeypatch):
    from PIL import Image
    from workbench.tools import background as bg
    monkeypatch.setattr(bg, "_find_hwnd", lambda c, w: (7, "LinkedIn"))
    pages = [Image.new("RGB", (400, 300), (i * 40, 0, 0)) for i in range(4)]
    state = {"i": 0}
    def cap(h):
        return pages[min(state["i"], 3)], (0, 0, 400, 300)           # page 3 repeats = end of document
    monkeypatch.setattr(bg, "_capture", cap)
    monkeypatch.setattr(bg, "_child_at", lambda h, x, y: h)
    monkeypatch.setattr(bg, "_u32", lambda: types.SimpleNamespace(PostMessageW=lambda *a: state.update(i=state["i"] + 1)))
    monkeypatch.setattr(bg.time, "sleep", lambda s: None)
    class L(FakeLLM):
        def vision(self, prompt, images, **k): return "sections on " + prompt.split(" of ")[0]
    ctx = Ctx(cfg, L())
    out = bg.win_scan(ctx, "LinkedIn", "what is missing?")
    assert "4 page(s)" in out and "Page 1" in out and "Page 4" in out and "reached the end" in out


def test_every_agent_can_see_the_screen_and_is_told_not_to_ask_for_screenshots(cfg):
    from workbench.tools.base import ToolBox, EYES
    for name in ("upwork_coach", "linkedin_ghostwriter", "generalist", "writer"):
        spec = AgentStore(cfg).get(name)
        assert set(EYES) <= set(ToolBox.expand(spec.tools)), name
    from workbench.agents.loop import build_system
    assert "NEVER ask the user for a screenshot" in build_system(AgentStore(cfg).get("upwork_coach"), "", None)


def test_agent_that_asks_for_a_screenshot_is_sent_to_look(cfg, monkeypatch):
    spec = AgentStore(cfg).get("upwork_coach")
    call = lambda n, a: {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}}]}
    llm = FakeLLM(["I need to see your profile screenshot. Can you upload it?", call("look_at_screen", {"question": "profile"}),
                   "Rating 7/10. Your profile headline is strong and clear; the gaps are featured work, recommendations and measurable results in each role."])
    monkeypatch.setattr(screen, "look_at_screen", lambda ctx, question, monitor=1: "a profile page")
    from workbench.tools import REGISTRY
    monkeypatch.setattr(REGISTRY["look_at_screen"], "fn", lambda ctx, question, monitor=1: "a profile page")
    ans, steps = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "rate my profile", model="m", system="x")
    assert steps and steps[0]["tool"] == "look_at_screen" and "headline" in ans


def test_one_line_stub_after_reading_is_pushed_into_a_full_answer(cfg):
    spec = AgentStore(cfg).get("computer_operator")
    call = lambda n, a: {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": n, "arguments": a}}]}
    llm = FakeLLM([call("list_windows", {}), "I've reviewed your complete", "Rating 7/10. Strong headline. Missing: featured work, recommendations. Do: add metrics."])
    ans, steps = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "rate my LinkedIn profile and say what to improve", model="m", system="x")
    assert "Rating 7/10" in ans


def test_followup_context_names_the_unanswered_request(cfg):
    from workbench import jobs
    jobs.submit_done(cfg, "rate my profile and how to improve", "I need a screenshot.")
    jid = jobs.submit(cfg, "just view my screen", spawn=False)
    got = {}
    class A:
        def __init__(self, c): pass
        def ask(self, task, **kw):
            got.update(kw)
            from types import SimpleNamespace as N
            return N(answer="ok", outputs=[], model="m", agent="a", spoken="ok", id="r")
    jobs.run_job(cfg, jid, assistant=A(cfg))
    assert "rate my profile and how to improve" in got["context"] and "real request is the earlier one" in got["context"]


def test_import_file_finds_and_copies_a_clip(cfg, tmp_path, monkeypatch):
    from workbench.tools import files
    home = tmp_path / "home"; (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "Valorant 2024.06.19 - 05.33.DVR.mp4").write_bytes(b"x" * 10)
    (home / "Downloads" / "notes.txt").write_text("hi")
    import os
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(home))
    ctx = Ctx(cfg, FakeLLM())
    out = files.import_file(ctx, "valorant clip".split()[0])
    assert "uploads/Valorant" in out.replace("\\", "/") and (ctx.workspace / "uploads" / "Valorant 2024.06.19 - 05.33.DVR.mp4").exists()
    assert "No file matching" in files.import_file(ctx, "zzz-nothing")


def test_upload_endpoint_streams_a_file_into_clips(cfg):
    import threading, urllib.request
    from http.server import ThreadingHTTPServer
    from workbench import ui
    import socket
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    st = ui.State(cfg, "tok", port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), ui.make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        data = b"\x00clipdata" * 5000
        req = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}/api/upload?name=..%2Fmy%20clip.mp4", data=data, method="POST",
                                     headers={"X-WB-Token": "tok", "Origin": f"http://127.0.0.1:{srv.server_port}"})
        r = json.loads(urllib.request.urlopen(req, timeout=10).read())
        assert r["path"] == "uploads/my clip.mp4" and r["bytes"] == len(data)        # path traversal stripped
        assert (st.workspace / "uploads" / "my clip.mp4").read_bytes() == data
        r = json.loads(urllib.request.urlopen(req, timeout=10).read())             # same clip attached to the next task
        assert r["path"] == "uploads/my clip.mp4" and r.get("reused") and len(list((st.workspace / "uploads").iterdir())) == 1
    finally:
        srv.shutdown()


def test_default_model_is_small_so_the_big_one_is_never_warmed(cfg):
    assert cfg.default_model == cfg.models.fast.name
    cfg.router.prefer_small = False
    assert cfg.default_model == cfg.models.main.name


def test_console_hiding_never_hides_gui_apps_we_launch(monkeypatch):
    import subprocess
    from workbench import runtime
    monkeypatch.setattr(runtime.os, "name", "nt")
    seen = []
    class P:
        _wb_hidden = False
        def __init__(self, *a, **kw): seen.append(kw)
    monkeypatch.setattr(subprocess, "Popen", P)
    monkeypatch.setattr(subprocess, "STARTUPINFO", type("SI", (), {"dwFlags": 0}), raising=False)
    monkeypatch.setattr(subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    runtime.hide_console_windows()
    subprocess.Popen(["chrome"], creationflags=0x00000008 | 0x00000200)       # the agent browser: DETACHED
    subprocess.Popen(["taskkill"])
    assert "startupinfo" not in seen[0] and seen[0]["creationflags"] == 0x208
    assert seen[1]["creationflags"] & 0x08000000 and seen[1]["startupinfo"] is not None


def test_speech_model_loads_exactly_once_even_with_concurrent_callers(cfg, monkeypatch):
    import threading, time as _t
    from workbench import voice
    loads = []
    class WM:
        def __init__(self, name, **kw):
            loads.append(name); _t.sleep(0.2)
        def transcribe(self, *a, **k): return iter([]), None
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=WM))
    monkeypatch.setattr(voice, "_whisper", None)
    monkeypatch.setattr(voice, "_unloader_started", [True])
    cfg.voice.stt_device = "cpu"
    ts = [threading.Thread(target=voice._load, args=(cfg,)) for _ in range(6)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(loads) == 1


def test_warm_runs_once_per_model(cfg, monkeypatch):
    from workbench.llm import Ollama
    calls = []
    monkeypatch.setattr(Ollama, "warm", lambda self, name: calls.append(name))
    monkeypatch.setattr(Ollama, "_warmed", set())
    o = Ollama(cfg)
    for _ in range(3):
        o.warm_once("m1")
    o.warm_once("m2")
    import time as _t; _t.sleep(0.2)
    assert sorted(calls) == ["m1", "m2"]


def test_housekeeping_never_uses_a_second_model(cfg):
    from workbench.assistant import Assistant
    a = Assistant(cfg, FakeLLM())
    assert a._factory_model() == cfg.default_model == cfg.models.fast.name


def test_triaged_task_is_not_routed_by_the_model_a_second_time(cfg, monkeypatch):
    from workbench import dispatch, jobs
    seen = {}
    monkeypatch.setattr(dispatch, "triage", lambda *a, **k: ("task", "", ""))
    monkeypatch.setattr(dispatch, "_triage_ok", lambda cfg: True)
    monkeypatch.setattr(jobs, "submit", lambda cfg, text, **kw: seen.update(kw) or "jid")
    dispatch.dispatch(cfg, "please do something unusual", via_voice=True)
    assert seen["routed"] is True
    seen.clear()
    dispatch.dispatch(cfg, "typed in the ui", via_voice=False)              # typed tasks skip triage: the router may ask the model once
    assert seen["routed"] is False


def test_big_media_is_streamed_with_range_support(cfg):
    import socket, threading, urllib.request
    from http.server import ThreadingHTTPServer
    from workbench import ui
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    st = ui.State(cfg, "tok", port)
    (st.workspace / "out").mkdir(parents=True, exist_ok=True)
    data = bytes(range(256)) * (21 * 1024 * 4)                       # ~21.5 MB
    (st.workspace / "out" / "v.mp4").write_bytes(data)
    srv = ThreadingHTTPServer(("127.0.0.1", port), ui.make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/files/out/v.mp4", headers={"X-WB-Token": "tok", "Range": "bytes=100-199"})
        r = urllib.request.urlopen(req, timeout=10)
        assert r.status == 206 and r.read() == data[100:200] and r.headers["Content-Range"] == f"bytes 100-199/{len(data)}"
    finally:
        srv.shutdown()


def test_setup_installs_extras_idempotently_with_injected_network(cfg):
    from workbench import setup_tools as st
    cmds, got = [], []
    class R:
        returncode = 0
    def run(cmd, **k):
        cmds.append(cmd)
        if cmd[:2] == ["git", "clone"]:                               # fake clone: create the files ComfyUI would have
            dest = Path(cmd[-1]); dest.mkdir(parents=True, exist_ok=True); (dest / "main.py").write_text("x"); (dest / "requirements.txt").write_text("")
        if "venv" in cmd:
            py = Path(cmd[-1]) / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
            py.parent.mkdir(parents=True, exist_ok=True); py.write_text("")
        return R()
    def fetch_fn(url, dest, say=print):
        got.append(url); dest.parent.mkdir(parents=True, exist_ok=True); dest.write_bytes(b"x"); return dest
    r = st.run_setup(cfg, gpu=True, kokoro=True, comfyui=True, say=lambda *a, **k: None, run=run, fetch_fn=fetch_fn, which=lambda n: n)
    assert r == {"gpu": True, "kokoro": True, "comfyui": True}
    assert any("nvidia-cudnn-cu12>=9,<10" in c for c in cmds if isinstance(c, list))
    assert [u.rsplit("/", 1)[1] for u in got] == ["kokoro-v1.0.onnx", "voices-v1.0.bin"]
    assert (cfg.resolve("data/models") / "voices-v1.0.bin").exists() and (st.comfy_dir(cfg) / "main.py").exists()
    assert (cfg.root / "comfyui.bat").read_text().count("--port 8188") == 1
    n = len(cmds); st.run_setup(cfg, comfyui=True, say=lambda *a, **k: None, run=run, fetch_fn=fetch_fn, which=lambda n: n)
    assert not any(c[:2] == ["git", "clone"] for c in cmds[n:])          # second run does not clone again


def test_fetch_is_resumable_and_skips_existing(tmp_path, monkeypatch):
    from workbench import setup_tools as st
    import io
    class Resp(io.BytesIO):
        status = 206
        headers = {"Content-Length": "5"}
        def __enter__(self): return self
        def __exit__(self, *a): pass
    seen = {}
    def fake_open(req, timeout=0):
        seen["range"] = req.headers.get("Range"); return Resp(b"world")
    monkeypatch.setattr(st.urllib.request, "urlopen", fake_open)
    dest = tmp_path / "f.bin"
    (tmp_path / "f.bin.part").write_bytes(b"hello")
    st.fetch("http://x/f.bin", dest, say=lambda *a, **k: None)
    assert seen["range"] == "bytes=5-" and dest.read_bytes() == b"helloworld"
    seen.clear(); st.fetch("http://x/f.bin", dest, say=lambda *a, **k: None)
    assert not seen                                                       # already downloaded: no request


def test_setup_status_line_and_failure_reason(capsys):
    from workbench import setup_tools as st
    import sys as _s
    lines = []
    r = st.stream_run([_s.executable, "-c", "print('Collecting torch'); print('ERROR: No space left on device'); raise SystemExit(1)"],
                      say=lambda *a, **k: lines.append(a[0] if a else ""), label="PyTorch (CUDA)")
    assert r.returncode == 1 and r.tail[-1] == "ERROR: No space left on device"
    assert any("FAILED: PyTorch (CUDA)" in x for x in lines)
    shown = []
    assert st._ok(r, lambda *a, **k: shown.append(a[0] if a else ""), "PyTorch") is False
    assert any("No space left" in x for x in shown) and any("disk is full" in x for x in shown)
    assert st.stream_run(["definitely-not-a-program-xyz"], say=lambda *a, **k: None).returncode == 127


def test_setup_one_crashing_extra_does_not_hide_the_others(cfg, monkeypatch):
    from workbench import setup_tools as st
    monkeypatch.setattr(st, "install_kokoro", lambda *a, **k: (_ for _ in ()).throw(OSError("disk gone")))
    monkeypatch.setattr(st, "install_gpu_libs", lambda *a, **k: True)
    said = []
    r = st.run_setup(cfg, gpu=True, kokoro=True, say=lambda *a, **k: said.append(a[0] if a else ""))
    assert r == {"gpu": True, "kokoro": False} and any("kokoro crashed: OSError: disk gone" in x for x in said)
