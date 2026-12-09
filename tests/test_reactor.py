"""replace_reactor: the user goes IN PLACE of the person reacting (not a side avatar); run_python files count as real work."""
from __future__ import annotations
import json
import random
import shutil
import subprocess
import pytest
from workbench.tools.base import Ctx, REGISTRY
from workbench.tools import reactor
from workbench.jobs import tool_facts


def test_track_locks_onto_the_reactor_not_game_characters():
    rnd = random.Random(3)
    samples = []
    for i in range(100):
        fs = []
        if not 40 <= i < 60:                                        # the reactor leaves for 4 s in the middle
            if i % 3:                                               # and the detector misses him now and then
                fs.append((0.72 + rnd.uniform(-0.01, 0.01), 0.16, 0.25, 0.14))
        fs += [(rnd.uniform(0.1, 0.9), rnd.uniform(0.4, 0.95), rnd.uniform(0.05, 0.3), 0.1) for _ in range(rnd.randint(0, 2))]
        samples.append(fs)
    tr = reactor.pick_track(samples, 0.2)
    assert abs(tr["center"][0] - 0.72) < 0.03 and abs(tr["center"][1] - 0.16) < 0.03
    assert tr["boxes"][1] and tr["boxes"][2]                    # short misses filled in
    assert all(tr["boxes"][i] is None for i in range(43, 57))   # really gone -> hidden, never a made-up person
    assert 0.6 < tr["present"] < 0.9
    tr.update(W=608, H=1080, dur=20)
    assert "top-right" in reactor.describe(tr) and "facecam" in reactor.describe(tr)


def test_vision_boxes_looks_and_head_shape():
    assert reactor._box([600, 100, 900, 300]) == pytest.approx((0.75, 0.2, 0.3, 0.2))
    assert reactor._box([900, 300, 600, 100]) == pytest.approx((0.75, 0.2, 0.3, 0.2))     # swapped corners
    assert reactor._box(None) is None and reactor._box([0, 0, 999, 999]) is None
    faces = {0: (0.7, 0.2, 0.2, 0.2), 2: (0.72, 0.2, 0.2, 0.2)}
    heads = {0: (0.7, 0.15, 0.36, 0.34), 2: (0.72, 0.15, 0.36, 0.34)}
    dx, dy, sw, sh = reactor.head_shape(faces, heads)
    assert dx == pytest.approx(0) and dy == pytest.approx(-0.25) and sw == pytest.approx(1.8) and sh == pytest.approx(1.7)
    assert reactor.head_shape({}, {}) == (0.0, -0.25, 1.7, 1.7)
    looks = {0.0: ("front", "neutral"), 4.0: ("right", "shocked")}
    assert reactor.look_at(looks, 1) == ("front", "neutral") and reactor.look_at(looks, 5) == ("right", "shocked")
    heads_ = {None: 1, ("right", "laughing"): 2}
    assert reactor.head_key(heads_, ("right", "shocked")) == ("right", "laughing")     # same facing beats the plain photo
    assert reactor.head_key(heads_, ("left", "shocked")) is None


def test_run_python_files_count_as_done_by_the_tools():
    rows = [{"result": "ran scripts/run_1.py: ok in 3.0 s\nstdout:\ndone\nnew files: exports/a.mp4, scripts/x.txt"},
            {"result": "ran scripts/run_2.py: ok in 0.1 s"}]
    facts = tool_facts(rows)
    assert "wrote exports/a.mp4" in facts and "x.txt" not in facts


class VisionLLM:
    """Answers the keyframe question with the reactor's face/head box, like Gemini or a local vision model."""
    def vision(self, prompt, images, **kw):
        if "Which way" in prompt:
            return "front"
        return json.dumps({"video": "a man reacting in a facecam at the top", "frames": [
            {"i": i + 1, "face": [560, 60, 860, 230], "head": [520, 0, 900, 250], "facing": "right", "mood": "shocked"}
            for i in range(len(images))]})


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_replace_reactor_end_to_end_on_a_small_video(cfg, monkeypatch):
    import numpy as np
    from PIL import Image
    ctx = Ctx(cfg, VisionLLM())
    ws = ctx.workspace
    (ws / "uploads").mkdir(parents=True, exist_ok=True)
    (ws / "gallery" / "me").mkdir(parents=True, exist_ok=True)
    src = ws / "uploads" / "react.mp4"                             # grey room, a 'face' box at the top right, content below
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=gray:s=320x568:d=4:r=15", "-f", "lavfi", "-i",
                    "sine=f=300:d=4", "-vf", "drawbox=x=180:y=34:w=96:h=96:color=0xC08060:t=fill,drawbox=x=0:y=300:w=320:h=268:color=blue:t=fill",
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True)
    img = np.full((400, 300, 3), 240, np.uint8)
    yy, xx = np.ogrid[:400, :300]
    img[((xx - 150) / 70) ** 2 + ((yy - 170) / 90) ** 2 <= 1] = (200, 150, 120)
    Image.fromarray(img).save(ws / "gallery" / "me" / "me.jpg")
    monkeypatch.setattr("workbench.tools.avatar._cutout", lambda p: (Image.open(p).convert("RGBA"), True))
    monkeypatch.setattr("workbench.tools.avatar.reaction_times", lambda ctx, src, dur: [(2.0, 1)])
    out = REGISTRY["replace_reactor"].fn(ctx, "uploads/react.mp4")
    assert out.startswith("wrote exports/react_me.mp4") and "vision model keyframes" in out and "facecam" in out
    assert "NOT" not in out and (ws / "exports" / "react_me_check.jpg").exists()
    probe = reactor._probe(ws / "exports" / "react_me.mp4")
    assert probe["W"] == 320 and probe["H"] == 568 and abs(probe["dur"] - 4) < 0.3
    a = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(src), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True).stdout
    b = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(ws / "exports" / "react_me.mp4"), "-frames:v", "1", "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    fa, fb = (np.frombuffer(x, np.uint8).reshape(568, 320, 3).astype(int) for x in (a, b))
    assert np.abs(fa[40:130, 185:270] - fb[40:130, 185:270]).mean() > 8     # the reactor's place changed
    assert np.abs(fa[380:560] - fb[380:560]).mean() < 4                     # the content being reacted to did not


def test_no_reactor_means_say_so_not_a_fake_swap(cfg, monkeypatch):
    monkeypatch.setattr(reactor, "analyse", lambda *a, **k: {"center": None, "present": 0.0, "boxes": [], "size": 0})
    ctx = Ctx(cfg, VisionLLM())
    (ctx.workspace / "uploads").mkdir(parents=True, exist_ok=True)
    (ctx.workspace / "uploads" / "game.mp4").write_bytes(b"x")
    (ctx.workspace / "gallery" / "me").mkdir(parents=True, exist_ok=True)
    (ctx.workspace / "gallery" / "me" / "me.jpg").write_bytes(b"x")
    with pytest.raises(RuntimeError, match="add_reactions"):
        REGISTRY["replace_reactor"].fn(ctx, "uploads/game.mp4")
