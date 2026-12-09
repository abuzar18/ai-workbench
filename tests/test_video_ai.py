"""Video AI tools: download (fake yt-dlp), dubbing pipeline (fake speech model + fake voice, real ffmpeg when installed), picture overlay."""
import json
import shutil
import subprocess
import pytest
from workbench.tools import video_ai as va, REGISTRY, Ctx
from tests.conftest import FakeLLM

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")


def _clip(ctx, rel="clips/in.mp4", seconds=3):
    p = ctx.safe_path(rel); p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=640x360:rate=25:duration={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(p)], check=True)
    return rel


def test_tools_registered_and_on_the_shorts_agent():
    import yaml
    for t in ("video_download", "dub_video", "overlay_picture"):
        assert t in REGISTRY
    spec = yaml.safe_load(open("agents/active/shorts_editor.yaml", encoding="utf-8"))
    assert {"video_download", "dub_video", "overlay_picture"} <= set(spec["tools"])


def test_language_names_and_codes():
    assert va._lang("ur") == "ur" and va._lang("Urdu") == "ur" and va._lang("hi-IN") == "hi"
    with pytest.raises(ValueError):
        va._lang("klingon")


def test_translate_lines_keeps_missing_lines_and_guides_the_model(cfg):
    segs = [{"start": 0, "end": 2, "text": "hello friends"}, {"start": 2, "end": 4, "text": "today we test"}]
    llm = FakeLLM([json.dumps({"lines": [{"i": 0, "text": "नमस्ते दोस्तों"}]}), json.dumps({"lines": [{"i": 1, "text": "टुडे वी टेस्ट"}]})])
    seen = {}
    orig = llm.chat
    def chat(prompt, **k):
        seen.setdefault("system", k.get("system")); seen.setdefault("prompt", prompt); return orig(prompt, **k)
    llm.chat = chat
    out = va.translate_lines(Ctx(cfg, llm), segs, "ur", guide="energetic, Pakistani audience")
    assert out == ["नमस्ते दोस्तों", "टुडे वी टेस्ट"]                    # line 1 dropped -> original kept, then transliterated (Roman -> Devanagari)
    assert "Devanagari" in seen["system"] and "Pakistani audience" in seen["system"] and '"seconds": 2' in seen["prompt"]


def test_build_track_places_lines_and_avoids_overlap():
    import numpy as np
    a, b = np.full(100, 0.5, np.float32), np.full(100, 0.25, np.float32)
    t = va.build_track([(0.0, a), (0.5, b)], sr=100, total=4)
    assert len(t) == 400 and t[10] == 0.5 and t[99] == 0.5
    assert t[105] == 0.25 and t[150] == 0.25 and t[300] == 0             # b moved after a (no talking over each other)


class FakeKokoro:
    def __init__(self): self.calls = []
    def create(self, text, voice, lang, speed=1.0):
        import numpy as np
        self.calls.append((text, voice, lang, round(speed, 2)))
        return np.full(int(24000 * 2.0 / speed), 0.1, np.float32), 24000     # 2 s of "speech" at speed 1


@needs_ffmpeg
def test_dub_video_end_to_end_with_real_ffmpeg(cfg, monkeypatch):
    ctx = Ctx(cfg, FakeLLM([json.dumps({"lines": [{"i": 0, "text": "हेलो"}, {"i": 1, "text": "दूसरी लाइन"}]})]))
    src = _clip(ctx)
    monkeypatch.setattr(va.voice_mod, "transcribe", lambda c, p, **k: ("", [{"start": 0.0, "end": 1.0, "text": "hi"},
                                                                       {"start": 1.5, "end": 3.0, "text": "second"}]))
    k = FakeKokoro()
    from workbench import _kokoro_cache
    monkeypatch.setattr(_kokoro_cache, "get", lambda c: (k, 24000))
    out = REGISTRY["dub_video"].fn(ctx, src, "ur", "out/dubbed.mp4", voice="male")
    assert "2 lines dubbed into Urdu" in out and ctx.safe_path("out/dubbed.mp4").stat().st_size > 1000
    assert k.calls[0][1:3] == ("hm_omega", "hi") and k.calls[1][3] == 1.6                # 2 s line in a 1 s slot -> sped up, capped at 1.6x
    assert "हेलो" in ctx.safe_path("out/dubbed.srt").read_text(encoding="utf-8")
    info = json.loads(REGISTRY["video_info"].fn(ctx, "out/dubbed.mp4"))
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}


@needs_ffmpeg
def test_overlay_picture_circle_and_square(cfg):
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=2)
    pic = ctx.safe_path("clips/me.png")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:size=400x300", "-frames:v", "1", str(pic)], check=True)
    out = REGISTRY["overlay_picture"].fn(ctx, src, "out/pip.mp4", picture="clips/me.png", position="top-left", size=0.25)
    assert "160px" in out and ctx.safe_path("out/pip.mp4").stat().st_size > 1000
    REGISTRY["overlay_picture"].fn(ctx, src, "out/pip2.mp4", picture="clips/me.png", shape="square", animate="pop", start=0.5, end=1.5)
    frame = ctx.safe_path("out/f.png")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", str(ctx.safe_path("out/pip.mp4")), "-frames:v", "1", str(frame)], check=True)
    assert frame.exists()


def test_video_download_uses_yt_dlp_and_returns_path(cfg, monkeypatch):
    ctx = Ctx(cfg, FakeLLM())
    class YDL:
        def __init__(self, opts): self.opts = opts
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def extract_info(self, url, download):
            p = ctx.safe_path("downloads/My_video [abc123].mp4"); p.write_bytes(b"x" * 10)
            return {"id": "abc123", "title": "My video", "duration": 61, "requested_downloads": [{"filepath": str(p)}]}
    seen = {}
    monkeypatch.setattr(va, "_yt_dlp", lambda: type("M", (), {"YoutubeDL": lambda self, o: seen.update(o) or YDL(o)})())
    out = REGISTRY["video_download"].fn(ctx, "https://www.youtube.com/watch?v=abc123", max_height=720)
    assert "downloads/My_video [abc123].mp4" in out and "61 s" in out and "height<=720" in seen["format"]
    with pytest.raises(ValueError):
        REGISTRY["video_download"].fn(ctx, "not a link")


def test_parse_script_timestamps_and_sentences():
    rows = va.parse_script("Hello friends. Today is fun!\n[0:12] Look here.\n1:05 - The end\n\n")
    assert rows == [(None, "Hello friends."), (None, "Today is fun!"), (12.0, "Look here."), (65.0, "The end")]


@needs_ffmpeg
def test_narrate_users_script_word_for_word_at_its_times(cfg, monkeypatch):
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=6)
    k = FakeKokoro()
    from workbench import _kokoro_cache
    monkeypatch.setattr(_kokoro_cache, "get", lambda c: (k, 24000))
    ctx.safe_path("scripts").mkdir(parents=True, exist_ok=True)
    ctx.safe_path("scripts/s.txt").write_text("Hello friends.\n[0:03] Watch this.", encoding="utf-8")
    out = REGISTRY["narrate_script"].fn(ctx, src, "scripts/s.txt", "out/narr.mp4", language="en")
    assert "2 lines voiced in English" in out and [c[0] for c in k.calls] == ["Hello friends.", "Watch this."]
    assert ctx.safe_path("out/narr.mp4").stat().st_size > 1000 and "WARNING" not in out
    k.calls.clear()
    out = REGISTRY["narrate_script"].fn(ctx, src, "One. Two. Three. Four.", "out/narr2.mp4", language="en")   # 4 x 2 s > 6 s video
    assert "sped up" in out and k.calls[-1][3] > 1.0


def test_window_last_seconds_is_the_end_of_the_video():
    assert va.window(300.0, last_seconds=15) == (285.0, 300.0)                   # the user's 'last 10 to 15 sec'
    assert va.window(300.0, first_seconds=20) == (0.0, 20.0)
    assert va.window(300.0, start=10, end=40) == (10.0, 40.0)
    assert va.window(8.0, last_seconds=15) == (0.0, 8.0)
    with pytest.raises(ValueError):
        va.window(300.0, start=50, end=20)


@needs_ffmpeg
def test_make_short_one_call(cfg, monkeypatch):
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=6)
    monkeypatch.setattr(va.voice_mod, "transcribe", lambda c, p, **k: ("", [{"start": 0.2, "end": 1.5, "text": "what a shot"}]))
    out = REGISTRY["make_short"].fn(ctx, src, last_seconds=3, title="INSANE ace: 1v5!")
    assert "seconds 3.0-6.0 of 6.0" in out and "9:16" in out and "1 caption lines" in out and "title" in out
    info = json.loads(REGISTRY["video_info"].fn(ctx, out.split("wrote ")[1].split(":")[0]))
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1080, 1920)


def test_agent_cannot_claim_files_it_never_made(cfg):
    from workbench.agents.loop import run_agent, missing_files
    from workbench.agents.spec import AgentStore
    from workbench.tools.base import ToolBox
    ctx = Ctx(cfg, FakeLLM())
    tb = ToolBox(ctx)
    ctx.safe_path("out").mkdir(parents=True, exist_ok=True)
    ctx.safe_path("out/real.mp4").write_bytes(b"x")
    assert missing_files(tb, "Made `out/real.mp4` and out/fake_285-300.mp4.") == ["out/fake_285-300.mp4"]
    spec = next(s for s in AgentStore(cfg).list_active() if s.name == "shorts_editor")
    llm = FakeLLM(["Done. Files: out/fake_285-300.mp4", "Sorry: only out/real.mp4 was made."])
    text, _ = run_agent(llm, tb, spec, "edit it", model="m", system="s")
    assert text == "Sorry: only out/real.mp4 was made." and len(llm.calls) == 2


def test_generate_image_drives_comfyui_api(cfg, monkeypatch):
    import httpx
    from workbench.tools import comfy
    ctx = Ctx(cfg, FakeLLM())
    with pytest.raises(RuntimeError, match="no image model"):
        REGISTRY["generate_image"].fn(ctx, "a cat")
    d = comfy.setup_tools.comfy_dir(cfg) / "models" / "checkpoints"; d.mkdir(parents=True); (d / "sd_xl_base_1.0.safetensors").write_bytes(b"x")
    seen = {}
    def handler(req):
        if req.url.path == "/prompt":
            seen["graph"] = json.loads(req.content)["prompt"]; return httpx.Response(200, json={"prompt_id": "p1"})
        if req.url.path == "/history/p1":
            return httpx.Response(200, json={"p1": {"outputs": {"9": {"images": [{"filename": "workbench_0001_.png", "subfolder": "", "type": "output"}]}}}})
        if req.url.path == "/view":
            return httpx.Response(200, content=b"PNGDATA")
        return httpx.Response(404)
    out = comfy.generate_image(ctx, "neon valorant thumbnail", width=770, height=1350, client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://c"),
                               start=lambda c: True)
    assert "images/workbench_0001_.png" in out and "768x1344" in out and ctx.safe_path("images/workbench_0001_.png").read_bytes() == b"PNGDATA"
    assert seen["graph"]["4"]["inputs"]["ckpt_name"] == "sd_xl_base_1.0.safetensors" and seen["graph"]["6"]["inputs"]["text"] == "neon valorant thumbnail"


@needs_ffmpeg
def test_overlay_uses_gallery_face_and_talks_on_speech(cfg):
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=3)                       # has a continuous tone = "speech"
    with pytest.raises(ValueError, match="gallery"):
        REGISTRY["overlay_picture"].fn(ctx, src, "exports/x.mp4")
    pic = ctx.safe_path("uploads/me.png"); pic.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:size=300x300", "-frames:v", "1", str(pic)], check=True)
    assert "default face" in REGISTRY["gallery_add"].fn(ctx, "uploads/me.png", use="my face")
    assert "gallery/me/me.png" in REGISTRY["gallery_list"].fn(ctx)
    out = REGISTRY["overlay_picture"].fn(ctx, src, "exports/talk.mp4")
    assert "me.png" in out and "talking on" in out and ctx.safe_path("exports/talk.mp4").stat().st_size > 1000


@needs_ffmpeg
def test_find_highlights_prefers_what_the_eyes_rate_high(cfg, monkeypatch):
    from workbench.tools import highlights as hl
    import numpy as np
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=4)
    motion = np.zeros(40, np.float32); loud = np.zeros(40, np.float32)
    motion[2:8] = 5; loud[2:8] = 0.5          # 1-4 s: lots of motion+sound (a menu)
    motion[24:30] = 3; loud[24:30] = 0.3      # 12-15 s: a bit less (the real action)
    monkeypatch.setattr(hl, "signals", lambda p: (motion, loud))
    monkeypatch.setattr(hl, "_look", lambda ctx, src, a, b, k: {"score": 2.0 if a < 6 else 9.0, "what": "menu" if a < 6 else "a triple kill"})
    rows = hl.find(ctx, src, seconds=4, count=2)
    assert rows[0]["what"] == "a triple kill" and len(rows) == 2
    assert "triple kill" in REGISTRY["find_highlights"].fn(ctx, src, 4, 2).split("\n")[1]
    rows = hl.find(ctx, src, seconds=4, count=2, look=False)
    assert rows[0]["start"] <= 2.0                       # without eyes: loudest/most motion first


@needs_ffmpeg
def test_low_vision_score_never_wins_on_motion_alone(cfg, monkeypatch):
    """Real run: a 2/10 buy-phase window with the most motion beat a 5/10 kill under a weighted mix. Vision must decide."""
    from workbench.tools import highlights as hl
    import numpy as np
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=4)
    motion = np.zeros(60, np.float32); loud = np.zeros(60, np.float32)
    motion[0:8] = 9; loud[0:8] = 0.9          # 0-4 s: buy phase, huge motion
    motion[30:38] = 1; loud[30:38] = 0.2      # 15-19 s: the kill, little motion
    monkeypatch.setattr(hl, "signals", lambda p: (motion, loud))
    monkeypatch.setattr(hl, "_look", lambda ctx, src, a, b, k: {"score": 2.0 if a < 6 else 5.0, "what": "buy phase" if a < 6 else "a kill"})
    assert hl.find(ctx, src, seconds=4, count=2)[0]["what"] == "a kill"
    monkeypatch.setattr(hl, "_look", lambda ctx, src, a, b, k: {"score": 2.0, "what": "menu"})
    assert "every candidate looks weak" in REGISTRY["find_highlights"].fn(ctx, src, 4, 2)


@needs_ffmpeg
def test_overlay_forgives_folder_picture_and_long_video_times(cfg):
    """Real run: the 8B agent passed picture='gallery/me' (a folder) and start=249,end=264 (times of the 300 s source) to a 15 s short."""
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=3)
    pic = ctx.safe_path("uploads/me.png"); pic.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:size=200x200", "-frames:v", "1", str(pic)], check=True)
    REGISTRY["gallery_add"].fn(ctx, "uploads/me.png")
    out = REGISTRY["overlay_picture"].fn(ctx, src, "exports/x.mp4", picture="gallery/me", start=249, end=264)
    assert "me.png" in out and ctx.safe_path("exports/x.mp4").stat().st_size > 1000


def test_agent_keeps_going_after_an_error_instead_of_promising(cfg):
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from workbench.tools.base import ToolBox
    ctx = Ctx(cfg, FakeLLM())
    tb = ToolBox(ctx)
    spec = next(s for s in AgentStore(cfg).list_active() if s.name == "shorts_editor")
    bad = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "video_info", "arguments": {"path": "nope.mp4"}}}]}
    llm = FakeLLM([bad, "The file was missing. I'll check the uploads folder.", "Done: nothing to edit, the clip is not in uploads/."])
    text, steps = run_agent(llm, tb, spec, "edit it", model="m", system="s")
    assert steps[0]["result"].startswith("ERROR") and text.startswith("Done:")


@needs_ffmpeg
def test_make_short_without_times_on_long_video_finds_the_moment(cfg, monkeypatch):
    from workbench.tools import highlights as hl
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=70)
    monkeypatch.setattr(va.voice_mod, "transcribe", lambda c, p, **k: ("", []))
    monkeypatch.setattr(hl, "find", lambda ctx, src, s, c, look=True: [{"start": 40.0, "end": 55.0, "peak": 47.0, "what": "a clutch"},
                                                                          {"start": 5.0, "end": 20.0, "peak": 9.0, "what": "an ace"}])
    out = REGISTRY["make_short"].fn(ctx, src)                                    # the 8B model forgot auto and times
    assert "seconds 40.0-55.0 of 70.0" in out and "a clutch" in out and "other good moments: 5-20 s: an ace" in out


def test_answer_gets_a_truthful_tool_footer():
    from workbench.jobs import tool_facts
    rows = [{"tool": "make_short", "result": "wrote exports/a.mp4: seconds 0.0-300.0 of 300.0"}, {"tool": "video_info", "result": "{...}"}]
    f = tool_facts(rows)
    assert "Done by the tools" in f and "seconds 0.0-300.0" in f and "video_info" not in f
    assert tool_facts([{"tool": "web_search", "result": "1. ..."}]) == ""


@needs_ffmpeg
def test_make_short_face_true_adds_the_bubble_in_one_call(cfg, monkeypatch):
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=4)
    monkeypatch.setattr(va.voice_mod, "transcribe", lambda c, p, **k: ("", []))
    out = REGISTRY["make_short"].fn(ctx, src, first_seconds=3, face=True)
    assert "face NOT added" in out and ctx.safe_path(out.split("wrote ")[1].split(":")[0]).exists()     # no gallery photo yet: short kept
    pic = ctx.safe_path("uploads/me.png"); pic.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:size=200x200", "-frames:v", "1", str(pic)], check=True)
    REGISTRY["gallery_add"].fn(ctx, "uploads/me.png")
    out = REGISTRY["make_short"].fn(ctx, src, first_seconds=3, face=True, output="exports/f.mp4")
    assert "(your face)" in out and ctx.safe_path("exports/f.mp4").stat().st_size > 1000


def test_agent_is_told_when_the_asked_photo_is_missing(cfg):
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from workbench.tools.base import ToolBox
    ctx = Ctx(cfg, FakeLLM())
    spec = next(s for s in AgentStore(cfg).list_active() if s.name == "shorts_editor")
    llm = FakeLLM(["Ready, with your photo as a commentary bubble!", "Sorry, the photo was not added: no video given."])
    text, _ = run_agent(llm, ToolBox(ctx), spec, "edit karo aur meri photo commentary ki tarah lagao", model="m", system="s")
    assert text.startswith("Sorry") and len(llm.calls) == 2


def test_attached_video_routes_to_the_video_editor_not_the_ideas_agent(cfg):
    from workbench.agents.spec import AgentStore
    from workbench.router import pick_agent
    specs = AgentStore(cfg).list_active()
    task = "[file: uploads/Valorant 2024.06.06 - 00.14.14.02.DVR.mp4] edit this beautyfully animated just lo9ike gaming dont cut between clips a sequessce needed"
    assert pick_agent(task, specs)[0].name == "shorts_editor"
    assert pick_agent("give me gaming channel name ideas", specs)[0].name == "gaming_creative"


@needs_ffmpeg
def test_edit_full_keeps_the_whole_video_and_animates_peaks(cfg, monkeypatch):
    from workbench.tools import highlights as hl
    import numpy as np
    ctx = Ctx(cfg, FakeLLM())
    src = _clip(ctx, seconds=12)
    monkeypatch.setattr(va.voice_mod, "transcribe", lambda c, p, **k: ("", [{"start": 1.0, "end": 2.5, "text": "nice shot"}]))
    sc = np.zeros(24, np.float32); sc[6] = 5; sc[18] = 4
    monkeypatch.setattr(hl, "signals", lambda p: (sc, sc)); monkeypatch.setattr(hl, "score", lambda m, l: sc)
    out = REGISTRY["edit_full"].fn(ctx, src, title="CLUTCH TIME")
    assert "FULL video 12.0 s kept (no cuts)" in out and "16:9" in out and "2 action moments at 0:03, 0:09" in out
    o = out.split("wrote ")[1].split(":")[0]
    info = json.loads(REGISTRY["video_info"].fn(ctx, o))
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (1920, 1080)
    assert abs(va._duration(ctx, o) - 12.0) < 0.3                                    # nothing was cut


def test_false_cannot_render_answer_gets_nudged(cfg):
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from workbench.tools.base import ToolBox
    spec = next(s for s in AgentStore(cfg).list_active() if s.name == "shorts_editor")
    llm = FakeLLM(["I can't actually render the video myself (I'm a text-based AI). Use CapCut.", "Rendering it now with edit_full."])
    text, _ = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "edit this video", model="m", system="s")
    assert text == "Rendering it now with edit_full." and len(llm.calls) == 2
