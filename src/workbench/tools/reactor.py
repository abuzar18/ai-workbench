"""replace_reactor: put the USER into a reaction video IN PLACE OF the person reacting (never a side avatar / corner bubble).

1. Understand the video first (`analyse`): sample 5 frames/s, find faces (OpenCV frontal + profile), lock onto the REACTOR (the
   face that stays in one place for most of the clip: a facecam box or a talking head), ignore game/movie characters, smooth the
   track, mark when the reactor leaves or turns away.
2. Replace:
   - hosted (a fal key is set, `wb video set`): crop the reactor's region, 10 s chunks through Wan 2.2 Animate Replace (the
     user's photo takes over the reactor's moves, expressions, lips and the room's light), paste back: the content being
     reacted to stays pixel-perfect.
   - local (always works, free): the user's head (cut out of his photo, hair included) is tracked onto the reactor's head:
     same position and size every frame, colours matched to the room light every half second, talks (bobs) with the audio,
     pops on the big moments, hidden when the reactor is hidden. Neck fades into the reactor's body.
Same length and size as the source, audio untouched. A before/after check image is written next to the video."""
from __future__ import annotations
import json
import math
import re
import subprocess
import time
from pathlib import Path
from .base import register, Ctx
from .media import _in, _out, _enc

REPLACE_MODEL = "fal-ai/wan/v2.2-14b/animate/replace"
POSE_MODEL = "fal-ai/nano-banana/edit"                      # the user's face in the reactor's angle/expression
SAMPLE_FPS = 5.0


# ------------------------------------------------------------------ 1. understand the video
def _probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, timeout=60)
    d = json.loads(r.stdout or "{}")
    s = (d.get("streams") or [{}])[0]
    num, _, den = str(s.get("r_frame_rate", "30/1")).partition("/")
    return {"W": int(s.get("width", 0)), "H": int(s.get("height", 0)), "fps": float(num) / float(den or 1),
            "dur": float((d.get("format") or {}).get("duration", 0))}


def _detector():
    import cv2
    base = cv2.data.haarcascades
    return cv2.CascadeClassifier(base + "haarcascade_frontalface_default.xml"), cv2.CascadeClassifier(base + "haarcascade_profileface.xml")


def faces_in(gray, front, prof) -> list[tuple[float, float, float, float]]:
    """All faces in one small grey frame as (cx, cy, w, h) in 0..1."""
    import cv2
    h, w = gray.shape[:2]
    mn = (max(16, w // 25),) * 2
    found = [tuple(f) for f in front.detectMultiScale(gray, 1.1, 5, minSize=mn)]
    for flip in (False, True):
        g = cv2.flip(gray, 1) if flip else gray
        for x, y, fw, fh in prof.detectMultiScale(g, 1.1, 6, minSize=mn):
            found.append((w - x - fw if flip else x, y, fw, fh))
    return [((x + fw / 2) / w, (y + fh / 2) / h, fw / w, fh / h) for x, y, fw, fh in found]


def _same(f, c) -> bool:
    """Same face: same place AND same size (small boxes on an eye or the mouth, or posters, do not count)."""
    return abs(f[0] - c[0]) < 0.5 * c[2] and abs(f[1] - c[1]) < 0.5 * c[3] and 0.7 < f[2] / c[2] < 1.45


def follow(frames: list, raw: list, size: tuple[float, float]) -> list:
    """Fill the samples where the detector missed the reactor (3/4 view, cap, glasses, headphones) by template matching the
    last known face patch near its last position; a poor match for long = really gone. frames: small grey images."""
    import cv2
    out = list(raw)
    tpl, prev = None, None
    for i, g in enumerate(frames):
        h, w = g.shape[:2]
        if out[i]:
            cx, cy, fw, fh = out[i]
            x0, y0 = int((cx - fw / 2) * w), int((cy - fh / 2) * h)
            p = g[max(0, y0):y0 + int(fh * h), max(0, x0):x0 + int(fw * w)]
            if p.size and p.shape[0] > 8 and p.shape[1] > 8:
                tpl = p.copy() if tpl is None or tpl.shape != p.shape else cv2.addWeighted(tpl, 0.5, p, 0.5, 0)
            prev = out[i]
            continue
        if tpl is None or prev is None:
            continue
        th, tw = tpl.shape[:2]
        sx0, sy0 = max(0, int((prev[0] - prev[2] * 1.1) * w)), max(0, int((prev[1] - prev[3] * 1.1) * h))
        sx1, sy1 = min(w, int((prev[0] + prev[2] * 1.1) * w)), min(h, int((prev[1] + prev[3] * 1.1) * h))
        win = g[sy0:sy1, sx0:sx1]
        if win.shape[0] <= th or win.shape[1] <= tw:
            continue
        res = cv2.matchTemplate(win, tpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, (mx, my) = cv2.minMaxLoc(res)
        if score > 0.5:
            out[i] = ((sx0 + mx + tw / 2) / w, (sy0 + my + th / 2) / h, prev[2], prev[3])
            prev = out[i]
    return out


def pick_track(samples: list[list[tuple]], step: float, max_gap_s: float = 1.5, frames: list | None = None) -> dict:
    """Lock onto the reactor: the face (same place AND same size) found in the most samples; game characters, posters and
    wrong boxes move around or change size. Pure without frames: samples = faces per sample.
    Returns {'center', 'size', 'boxes': [(cx, cy, w, h) | None per sample], 'present'}."""
    cand = [f for fs in samples for f in fs]
    if not cand:
        return {"center": None, "size": 0.0, "boxes": [None] * len(samples), "present": 0.0}

    def support(c):                                       # how many samples have the same face (place + size)
        return sum(any(_same(f, c) for f in fs) for fs in samples)
    best = max(cand[:: max(1, len(cand) // 400)], key=support)
    near = [f for f in cand if _same(f, best)]
    med = lambda xs: sorted(xs)[len(xs) // 2]
    size = med([f[2] for f in near])
    hsize = med([f[3] for f in near])
    c = (med([f[0] for f in near]), med([f[1] for f in near]))
    raw: list = []
    prev = c
    for fs in samples:
        ok = [f for f in fs if 0.7 * size < f[2] < 1.45 * size and abs(f[0] - prev[0]) < 1.2 * size and abs(f[1] - prev[1]) < 1.2 * hsize]
        f = min(ok, key=lambda f: (f[0] - prev[0]) ** 2 + (f[1] - prev[1]) ** 2) if ok else None
        if f:                                                # one size for the whole track (profile/frontal boxes differ)
            f = (f[0], f[1], size, hsize)
        raw.append(f)
        if f:
            prev = (f[0], f[1])
    if frames is not None:
        raw = follow(frames, raw, (size, hsize))
    gap = int(max_gap_s / step)                              # short misses (blink, quick turn) are filled in, long ones = hidden
    known = [i for i, f in enumerate(raw) if f]
    boxes = list(raw)
    for a, b in zip(known, known[1:]):
        if 1 < b - a <= gap + 1:
            for i in range(a + 1, b):
                k = (i - a) / (b - a)
                boxes[i] = tuple(raw[a][j] * (1 - k) + raw[b][j] * k for j in range(4))
    sm = []                                                  # smooth: no jitter
    for i, f in enumerate(boxes):
        if not f:
            sm.append(None)
            continue
        win = [boxes[j] for j in range(max(0, i - 2), min(len(boxes), i + 3)) if boxes[j]]
        sm.append(tuple(sum(w[j] for w in win) / len(win) for j in range(4)))
    return {"center": c, "size": size, "boxes": sm, "present": sum(1 for f in sm if f) / max(1, len(sm))}


KEY_Q = ("These are {n} frames (in order) from a reaction video. Find the REAL PERSON on camera who is reacting (usually in a "
         "facecam box or talking to the camera), NOT characters inside the game/movie/content being reacted to. For EACH frame give "
         "that person's FACE box (forehead to chin, ear to ear) and HEAD box (including hair, cap, headphones) as numbers 0-1000 of "
         "the image width (x) and height (y), which way the face is turned as seen by the viewer (facing: left | right | front) and "
         "the expression (mood: neutral | talking | shocked | laughing | smiling). If the person is not visible in a frame, use null. "
         "Also say in one sentence what the video is and where the reacting person is. JSON only: {{\"video\": \"...\", \"frames\": "
         "[{{\"i\": 1, \"face\": [x0, y0, x1, y1], \"head\": [x0, y0, x1, y1], \"facing\": \"right\", \"mood\": \"shocked\"}}, ...]}}")
FACINGS, MOODS = ("left", "right", "front"), ("neutral", "talking", "shocked", "laughing", "smiling")


def _box(v) -> tuple | None:
    """[x0, y0, x1, y1] on 0-1000 -> (cx, cy, w, h) on 0-1. Pure."""
    try:
        x0, y0, x1, y1 = (float(a) / 1000 for a in v[:4])
    except (TypeError, ValueError, IndexError):
        return None
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    if not (0.01 < x1 - x0 < 0.95 and 0.01 < y1 - y0 < 0.95):
        return None
    return ((x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0)


def vision_keys(ctx: Ctx, path: Path, dur: float, work: Path, every: float = 2.0, batch: int = 8) -> dict:
    """Understand the video first: the connected vision model (cloud brain or local) looks at one frame every `every` s and
    returns the reactor's face + head box and what the video is. {'faces': {time: box}, 'heads': {time: box}, 'video': str}."""
    import glob
    every = max(min(every, dur / 8), dur / 60, 0.25)          # at least ~8 frames (short clips), at most 60
    work.mkdir(parents=True, exist_ok=True)
    for old in glob.glob(str(work / "key_*.jpg")):
        Path(old).unlink()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vf", f"fps=1/{every:.3f},scale=512:-2", "-q:v", "4",
                    str(work / "key_%03d.jpg")], capture_output=True, timeout=600)
    keys = sorted(work.glob("key_*.jpg"))
    out = {"faces": {}, "heads": {}, "looks": {}, "files": {}, "video": ""}
    if not keys or getattr(ctx, "llm", None) is None:
        return out
    box = {"type": "array", "items": {"type": "number"}}
    schema = {"type": "object", "properties": {"video": {"type": "string"}, "frames": {"type": "array", "items": {
        "type": "object", "properties": {"i": {"type": "integer"}, "face": box, "head": box, "facing": {"type": "string", "enum": list(FACINGS)},
                                         "mood": {"type": "string", "enum": list(MOODS)}}, "required": ["i"]}}},
        "required": ["frames"]}
    for s in range(0, len(keys), batch):
        part = keys[s:s + batch]
        q = KEY_Q.format(n=len(part))
        try:
            try:
                raw = ctx.llm.vision(q, [str(p) for p in part], json_mode=True, schema=schema)
            except TypeError:
                raw = ctx.llm.vision(q, [str(p) for p in part])
            m = re.search(r"\{.*\}", raw or "", re.S)
            d = json.loads(m.group(0)) if m else {}
        except Exception:
            continue
        out["video"] = out["video"] or str(d.get("video", ""))[:200]
        for k, fr in enumerate(d.get("frames") or []):
            if not isinstance(fr, dict):
                continue
            i = int(fr.get("i", k + 1)) - 1 if str(fr.get("i", "")).isdigit() else k
            if not 0 <= i < len(part):
                continue
            t = (s + i) * every
            f, hd = _box(fr.get("face")), _box(fr.get("head"))
            if f:
                out["faces"][t] = f
                out["files"][t] = part[i]
                fc = str(fr.get("facing", "front")).lower()
                md = str(fr.get("mood", "neutral")).lower()
                out["looks"][t] = (fc if fc in FACINGS else "front", md if md in MOODS else "neutral")
            if hd:
                out["heads"][t] = hd
    return out


def look_at(looks: dict, t: float) -> tuple[str, str] | None:
    """The reactor's facing + mood at time t (the latest keyframe at or before t). Pure."""
    best = None
    for k in sorted(looks):
        if k <= t + 0.01:
            best = looks[k]
        else:
            break
    return best or (looks[min(looks)] if looks else None)


def match_poses(ctx: Ctx, photo: Path, keys: dict, work: Path, max_poses: int = 4) -> dict:
    """AI pictures of the USER in the reactor's own head angle and expression (one per look that appears most), so the swap
    turns and reacts like the original. {look: image path}. Empty when no image model is available."""
    from collections import Counter
    from PIL import Image
    try:
        from .. import providers
        p = providers.get(ctx.cfg)
    except Exception:
        p = None
    from ..videogen import engine as video_engine
    p_ok = bool(p and p.can("image"))
    fal_ok = bool(video_engine(ctx.cfg))
    if not (p_ok or fal_ok) or not keys.get("looks"):
        return {}
    made = {}
    for look, _ in Counter(keys["looks"].values()).most_common(max_poses):
        t = next(k for k in sorted(keys["looks"]) if keys["looks"][k] == look)
        frame, (cx, cy, w, h) = Image.open(keys["files"][t]), keys["heads"].get(t) or keys["faces"][t]
        W, H = frame.size
        ref = work / f"ref_{look[0]}_{look[1]}.jpg"
        frame.crop((int(max(0, (cx - w * 0.8) * W)), int(max(0, (cy - h * 0.8) * H)), int(min(W, (cx + w * 0.8) * W)),
                    int(min(H, (cy + h * 1.2) * H)))).convert("RGB").save(ref)
        out = work / f"me_{look[0]}_{look[1]}.png"
        if out.exists():                                     # made in an earlier run: reuse (same photo, same look)
            made[look] = out
            continue
        prompt = (f"Photo-real head-and-shoulders picture of the person in the FIRST image (keep his exact identity: face shape, skin "
                  f"tone, eyes, nose, hair, beard). Give him the SAME head angle (turned {look[0]} as seen by the viewer), the SAME "
                  f"facial expression ({look[1]}, mouth like the person in the second image) and the same lighting direction as the "
                  f"person in the SECOND image. Do not copy the second person's face, cap, glasses or headphones. Plain white "
                  f"background, no text.")
        ok = False
        if p_ok:
            try:
                ok = bool(p.image(prompt, out, aspect="1:1", refs=[photo, ref])) and out.exists()
            except Exception:
                ok = False
            p_ok = ok                                        # quota / no access: stop asking this one
        if not ok and fal_ok:
            try:
                ok = bool(fal_image(ctx.cfg, prompt, [photo, ref], out))
            except Exception:
                fal_ok = False
        if ok:
            made[look] = out
        elif not p_ok and not fal_ok:
            break
    return made


def fal_image(cfg, prompt: str, refs: list[Path], out: Path, client=None) -> Path | None:
    """Image editing with reference pictures on the same hosted key as the videos (fal: Nano Banana edit)."""
    import base64
    import httpx
    from ..videogen import engine, FAL
    e = engine(cfg)
    if not e:
        return None
    http = client or httpx.Client(timeout=300)
    hdr = {"Authorization": f"Key {e['key']}"}
    uris = [("data:image/png;base64," if r.suffix.lower() == ".png" else "data:image/jpeg;base64,") + base64.b64encode(r.read_bytes()).decode()
            for r in refs]
    r = http.post(f"{FAL}/{POSE_MODEL}", headers=hdr, json={"prompt": prompt, "image_urls": uris, "num_images": 1})
    if r.status_code >= 400:
        raise RuntimeError(f"{POSE_MODEL}: {r.status_code} {r.text[:160]}")
    job = r.json()
    status_url = job.get("status_url") or f"{FAL}/{POSE_MODEL}/requests/{job['request_id']}/status"
    result_url = job.get("response_url") or f"{FAL}/{POSE_MODEL}/requests/{job['request_id']}"
    end = time.time() + 300
    while time.time() < end:
        st = http.get(status_url, headers=hdr).json()
        if st.get("status") == "COMPLETED":
            res = http.get(result_url, headers=hdr).json()
            url = next((i.get("url") for i in res.get("images", []) if i.get("url")), None)
            if not url:
                return None
            out.write_bytes(http.get(url, follow_redirects=True, timeout=120).content)
            return out
        if st.get("status") in ("FAILED", "ERROR"):
            raise RuntimeError(f"{POSE_MODEL} failed")
        time.sleep(3)
    return None


def photo_facing(ctx: Ctx, photo: Path) -> str:
    """Which way the user's own photo looks (to mirror it toward the reactor's side when no AI pose is available)."""
    try:
        raw = ctx.llm.vision("Which way is this person's face turned, as seen by the viewer? Answer one word: left, right or front.", [str(photo)])
        w = (raw or "").strip().lower()
        return next((f for f in FACINGS if f in w), "front")
    except Exception:
        return "front"


def head_shape(faces: dict, heads: dict) -> tuple[float, float, float, float]:
    """Where the whole head (cap, hair, headphones) sits relative to the face: (dx, dy, sw, sh) in face sizes. Pure."""
    rows = [((heads[t][0] - faces[t][0]) / faces[t][2], (heads[t][1] - faces[t][1]) / faces[t][3], heads[t][2] / faces[t][2],
             heads[t][3] / faces[t][3]) for t in faces if t in heads]
    if len(rows) < 2:
        return (0.0, -0.25, 1.7, 1.7)
    med = lambda xs: sorted(xs)[len(xs) // 2]
    dx, dy, sw, sh = (med([r[j] for r in rows]) for j in range(4))
    return (max(-0.6, min(dx, 0.6)), max(-0.8, min(dy, 0.3)), max(1.1, min(sw, 2.6)), max(1.1, min(sh, 2.6)))


def analyse(path: Path, width: int = 480, ctx: Ctx | None = None, work: Path | None = None) -> dict:
    """Where the reactor is, every 0.2 s. With a vision model: it finds the reactor on keyframes (accurate with caps, glasses,
    headphones, side views), template tracking fills the frames between. Without one: OpenCV face detection on every sample."""
    import cv2
    import numpy as np
    info = _probe(path)
    W, H = info["W"], info["H"]
    keys = vision_keys(ctx, path, info["dur"], work or path.parent / "_keys") if ctx is not None else {"faces": {}, "heads": {}, "video": ""}
    use_vision = len(keys["faces"]) >= 3
    h = int(round(width * H / max(1, W) / 2)) * 2
    proc = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={SAMPLE_FPS},scale={width}:{h}", "-f", "rawvideo",
                             "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
    front, prof = _detector()
    samples, frames = [], []
    sw = 240                                                 # small copies kept for tracking between detections
    while True:
        buf = proc.stdout.read(width * h)
        if len(buf) < width * h:
            break
        g = cv2.equalizeHist(np.frombuffer(buf, np.uint8).reshape(h, width))
        samples.append([] if use_vision else faces_in(g, front, prof))
        frames.append(cv2.resize(g, (sw, int(h * sw / width))))
    proc.wait()
    if use_vision:
        for t, b in keys["faces"].items():
            i = int(round(t * SAMPLE_FPS))
            if i < len(samples):
                samples[i] = [b]
    ts = sorted(keys["faces"])
    gaps = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    every = min(gaps) if gaps else 2.0
    tr = pick_track(samples, 1 / SAMPLE_FPS, max_gap_s=(every * 1.6 if use_vision else 1.5), frames=frames)
    tr.update(info)
    tr["head"] = head_shape(keys["faces"], keys["heads"])
    tr["video"] = keys["video"]
    tr["looks"] = keys.get("looks") or {}
    tr["keys"] = keys
    tr["source"] = "vision model keyframes + tracking" if use_vision else "OpenCV face detection"
    return tr


def describe(tr: dict) -> str:
    if not tr.get("center"):
        return "no person reacting was found (no face stays on screen)"
    cx, cy = tr["center"]
    where = ("top" if cy < 0.34 else "bottom" if cy > 0.66 else "middle") + ("-left" if cx < 0.34 else "-right" if cx > 0.66 else "")
    hidden, run = 0, False
    for b in tr["boxes"]:
        if b is None and not run:
            hidden += 1
        run = b is None
    kind = "a facecam box" if tr["size"] < 0.35 and not 0.38 < cy < 0.62 else "a talking head filling the frame"
    return (f"reactor found in {tr['present'] * 100:.0f}% of the clip, {kind} at the {where} (face {tr['size'] * 100:.0f}% of the "
            f"width), hidden/turned away {hidden} time(s)")


# ------------------------------------------------------------------ 2a. local: the user's head on the reactor's head
def head_from_photo(photo: Path):
    """(RGBA uint8 head with hair and a fading neck, face box (x, y, w, h) inside it)."""
    import cv2
    import numpy as np
    from .avatar import _cutout
    cut, _ = _cutout(photo)
    a = np.array(cut.convert("RGBA"))
    gray = cv2.cvtColor(a[..., :3], cv2.COLOR_RGB2GRAY)
    front, _ = _detector()
    fs = front.detectMultiScale(gray, 1.1, 5, minSize=(max(24, a.shape[1] // 12),) * 2)
    if len(fs):
        x, y, w, h = max(fs, key=lambda f: f[2] * f[3])
    else:                                                    # no face found: assume the top of the cut-out is the head
        w = int(a.shape[1] * 0.45)
        h = int(w * 1.25)
        x, y = (a.shape[1] - w) // 2, int(a.shape[0] * 0.08)
    x0, x1 = max(0, int(x - 0.5 * w)), min(a.shape[1], int(x + 1.5 * w))
    y0, y1 = max(0, int(y - 0.7 * h)), min(a.shape[0], int(y + 1.22 * h))
    head = a[y0:y1, x0:x1].copy()
    al = head[..., 3].astype(np.float32)
    hh = head.shape[0]
    fade_from = int((y + 1.0 * h - y0))                     # neck fades out below the chin (no shirt shows)
    if fade_from < hh:
        ramp = np.clip(1 - (np.arange(hh) - fade_from) / max(1, hh - fade_from), 0, 1)
        al *= ramp[:, None]
    al = cv2.GaussianBlur(al, (0, 0), max(1.0, w / 60))
    head[..., 3] = np.clip(al, 0, 255).astype(np.uint8)
    return head, (x - x0, y - y0, w, h)


def match_colour(head_lab, region_bgr, strength: float = 0.6):
    """Shift the head's colours toward the room light on the reactor's face (mean/std in LAB). Pure."""
    import cv2
    import numpy as np
    t = cv2.cvtColor(region_bgr, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
    h = head_lab.reshape(-1, 3)
    hm, hs = h.mean(0), h.std(0) + 1e-3
    tm, ts = t.mean(0), t.std(0) + 1e-3
    ts = np.clip(ts, hs * 0.6, hs * 1.6)                     # never flatten or blow out the face
    new = (h - hm) / hs * ts + tm
    out = h * (1 - strength) + new * strength
    out[:, 0] = h[:, 0] * (1 - strength * 0.7) + new[:, 0] * strength * 0.7     # light: a bit gentler
    return cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8).reshape(head_lab.shape), cv2.COLOR_LAB2BGR)


def loudness(path: Path, fps: float, n: int):
    """0..1 voice level per video frame (the head 'talks' with it)."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=600)
    a = np.frombuffer(r.stdout, np.int16).astype(np.float32)
    if not len(a):
        return np.zeros(n)
    hop = 8000 / fps
    rms = np.array([np.sqrt(np.mean(a[int(i * hop):int((i + 1) * hop)] ** 2) + 1e-6) if int(i * hop) < len(a) else 0.0 for i in range(n)])
    ref = np.percentile(rms[rms > 0], 90) if (rms > 0).any() else 1.0
    env = np.clip(rms / (ref + 1e-6), 0, 1)
    k = max(1, int(fps / 8))
    return np.convolve(env, np.ones(k) / k, mode="same")


def box_at(tr: dict, t: float):
    i = t * SAMPLE_FPS
    a = int(i)
    bs = tr["boxes"]
    if a >= len(bs) or not bs[a]:
        return None
    b = bs[a + 1] if a + 1 < len(bs) and bs[a + 1] else bs[a]
    k = i - a
    return tuple(bs[a][j] * (1 - k) + b[j] * k for j in range(4))


def head_key(heads: dict, look):
    """Which of the user's pictures fits the reactor's current look: the exact AI pose, else one with the same facing (AI pose
    or the mirrored photo), else the base photo. Returns a key of heads. Pure."""
    if look in heads:
        return look
    if look:
        same = [k for k in heads if k and k[0] == look[0]]
        if same:
            return same[0]
    return None


def clean_plate(frame, hx: float, hy: float, hw: float, hh: float, chin: float | None = None) -> None:
    """Paint the ORIGINAL head (cap, headphones, beard) out of the frame before the user's head goes on, so nothing of the
    old person peeks out at the edges (inpainting on a small copy of the region, soft oval edge)."""
    import cv2
    import numpy as np
    H, W = frame.shape[:2]
    x0, y0 = int(max(0, hx - hw * 0.75)), int(max(0, hy - hh * 0.75))
    x1, y1 = int(min(W, hx + hw * 0.75)), int(min(H, hy + hh * 0.75))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return
    roi = frame[y0:y1, x0:x1]
    k = max(1.0, max(roi.shape[:2]) / 140)                   # small copy: fast, and inpainting is blurry anyway
    small = cv2.resize(roi, (max(4, int(roi.shape[1] / k)), max(4, int(roi.shape[0] / k))), interpolation=cv2.INTER_AREA)
    m = np.zeros(small.shape[:2], np.uint8)
    cv2.ellipse(m, (int((hx - x0) / k), int((hy - y0) / k)), (max(1, int(hw * 0.55 / k)), max(1, int(hh * 0.62 / k))), 0, 0, 360, 255, -1)
    if chin is not None:                                     # keep the original neck and shirt: the new head fades into them
        m[max(0, int((chin - y0) / k)):] = 0
    filled = cv2.inpaint(small, m, 3, cv2.INPAINT_TELEA)
    big = cv2.resize(filled, (roi.shape[1], roi.shape[0]), interpolation=cv2.INTER_LINEAR)
    mm = cv2.GaussianBlur(cv2.resize(m, (roi.shape[1], roi.shape[0])).astype(np.float32) / 255.0, (0, 0), max(1.0, hw / 25))[..., None]
    frame[y0:y1, x0:x1] = (roi * (1 - mm) + big * mm).astype(np.uint8)


def render_local(src: Path, out: Path, tr: dict, heads: dict, reactions: list[float], enc: list[str]) -> int:
    """Every frame: the original head painted out, then the user's picture for the reactor's current look (facing + mood)
    scaled, placed, coloured and animated onto it. heads: {look | None: (rgba head, face box)}. Returns frames with the user."""
    import cv2
    import numpy as np
    W, H, fps = tr["W"], tr["H"], tr["fps"] or 30.0
    n = int(tr["dur"] * fps) + 2
    env = loudness(src, fps, n)
    prepared = {}
    for k, (hd, hf) in heads.items():
        rgb = hd[..., :3][..., ::-1].copy()
        prepared[k] = (hd, hf, rgb, hd[..., 3], cv2.cvtColor(rgb, cv2.COLOR_BGR2LAB))
    hdx, hdy, hsw, hsh = tr.get("head") or (0.0, -0.25, 1.7, 1.7)
    looks = tr.get("looks") or {}
    coloured, next_col, cur = None, -1.0, None
    cap = cv2.VideoCapture(str(src))
    ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:.5f}",
                           "-i", "-", "-i", str(src), "-map", "0:v", "-map", "1:a?", *enc, "-c:a", "copy", "-shortest", str(out)],
                          stdin=subprocess.PIPE)
    i = used = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t = i / fps
            b = box_at(tr, t)
            if b:
                cx, cy, fw, fh = b[0] * W, b[1] * H, b[2] * W, b[3] * H
                e = float(env[min(i, len(env) - 1)])
                pop = sum(math.exp(-((t - r) * 3.0) ** 2) for r in reactions)
                key = head_key(heads, look_at(looks, t))
                head, hface, rgb, alpha, lab = prepared[key]
                s = fw * 1.12 / hface[2] * (1 + 0.035 * e + 0.10 * min(pop, 1.5))
                if t >= next_col or key != cur:            # light can change (screen glow, lamp): re-match twice a second
                    x0, y0 = int(max(0, cx - fw / 2)), int(max(0, cy - fh / 2))
                    reg = frame[y0:int(min(H, cy + fh / 2)), x0:int(min(W, cx + fw / 2))]
                    coloured = match_colour(lab, reg) if reg.size > 300 else rgb
                    next_col, cur = t + 0.5, key
                clean_plate(frame, cx + hdx * fw, cy + (hdy - 0.08) * fh, hsw * fw, (hsh + 0.15) * fh, chin=cy + 0.42 * fh)
                hw, hh = max(2, int(head.shape[1] * s)), max(2, int(head.shape[0] * s))
                im = cv2.resize(coloured, (hw, hh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
                al = cv2.resize(alpha, (hw, hh), interpolation=cv2.INTER_LINEAR)
                ang = 2.2 * math.sin(t * 1.3) + 3.0 * e * math.sin(t * 9) + 4.0 * min(pop, 1) * math.sin(t * 14)
                if abs(ang) > 0.3:
                    m = cv2.getRotationMatrix2D((hw / 2, hh / 2), ang, 1.0)
                    im = cv2.warpAffine(im, m, (hw, hh), borderMode=cv2.BORDER_CONSTANT)
                    al = cv2.warpAffine(al, m, (hw, hh), borderMode=cv2.BORDER_CONSTANT)
                fcx, fcy = (hface[0] + hface[2] / 2) * s, (hface[1] + hface[3] / 2) * s
                x, y = int(cx - fcx), int(cy - fcy - 0.05 * fh - 0.04 * fh * e)
                xa, ya, xb, yb = max(0, x), max(0, y), min(W, x + hw), min(H, y + hh)
                if xb > xa and yb > ya:
                    a = al[ya - y:yb - y, xa - x:xb - x].astype(np.float32)[..., None] / 255.0
                    roi = frame[ya:yb, xa:xb].astype(np.float32)
                    frame[ya:yb, xa:xb] = (roi * (1 - a) + im[ya - y:yb - y, xa - x:xb - x].astype(np.float32) * a).astype(np.uint8)
                    used += 1
            ff.stdin.write(frame.tobytes())
            i += 1
    finally:
        cap.release()
        ff.stdin.close()
        ff.wait()
    if ff.returncode != 0:
        raise RuntimeError("ffmpeg could not write the replaced video")
    return used


# ------------------------------------------------------------------ 2b. hosted: Wan 2.2 Animate Replace on the reactor's region
def region(tr: dict) -> tuple[int, int, int, int]:
    """The crop around the reactor (head, shoulders, the room around them) in pixels, even sizes. Pure."""
    W, H = tr["W"], tr["H"]
    bs = [b for b in tr["boxes"] if b]
    x0 = min(b[0] - b[2] * 1.7 for b in bs) * W
    x1 = max(b[0] + b[2] * 1.7 for b in bs) * W
    y0 = min(b[1] - b[3] * 1.5 for b in bs) * H
    y1 = max(b[1] + b[3] * 2.2 for b in bs) * H
    x0, y0 = max(0, int(x0)) // 2 * 2, max(0, int(y0)) // 2 * 2
    x1, y1 = min(W, int(x1)) // 2 * 2, min(H, int(y1)) // 2 * 2
    return x0, y0, x1 - x0, y1 - y0


def fal_run(cfg, model: str, args: dict, out: Path, client=None, wait_s: float = 1200) -> Path:
    """Submit to the fal queue, wait, download the video."""
    import httpx
    from ..videogen import engine, FAL
    e = engine(cfg)
    if not e:
        raise RuntimeError("no hosted video key (wb video set KEY)")
    http = client or httpx.Client(timeout=300)
    hdr = {"Authorization": f"Key {e['key']}"}
    r = http.post(f"{FAL}/{model}", headers=hdr, json=args)
    if r.status_code >= 400:
        raise RuntimeError(f"{model}: {r.status_code} {r.text[:200]}")
    job = r.json()
    status_url = job.get("status_url") or f"{FAL}/{model}/requests/{job['request_id']}/status"
    result_url = job.get("response_url") or f"{FAL}/{model}/requests/{job['request_id']}"
    end = time.time() + wait_s
    while time.time() < end:
        st = http.get(status_url, headers=hdr).json()
        if st.get("status") == "COMPLETED":
            res = http.get(result_url, headers=hdr).json()
            url = (res.get("video") or {}).get("url")
            if not url:
                raise RuntimeError(f"{model} returned no video: {str(res)[:200]}")
            out.write_bytes(http.get(url, follow_redirects=True, timeout=300).content)
            return out
        if st.get("status") in ("FAILED", "ERROR"):
            raise RuntimeError(f"{model} failed: {str(st)[:200]}")
        time.sleep(5)
    raise RuntimeError(f"{model} took longer than {int(wait_s)} s")


def render_hosted(cfg, src: Path, out: Path, tr: dict, photo: Path, work: Path, enc: list[str], chunk_s: float = 10.0,
                  client=None) -> int:
    import base64
    x, y, w, h = region(tr)
    img = "data:image/jpeg;base64," + base64.b64encode(photo.read_bytes()).decode()
    parts = []
    n = max(1, math.ceil(tr["dur"] / chunk_s))
    for k in range(n):
        piece = work / f"in_{k:03d}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{k * chunk_s:.3f}", "-t", f"{chunk_s:.3f}", "-i", str(src), "-vf",
                        f"crop={w}:{h}:{x}:{y},scale='min(1280,iw)':-2", "-an", "-c:v", "libx264", "-crf", "26", "-preset", "veryfast",
                        str(piece)], check=True, timeout=600)
        vid = "data:video/mp4;base64," + base64.b64encode(piece.read_bytes()).decode()
        got = fal_run(cfg, REPLACE_MODEL, {"video_url": vid, "image_url": img, "resolution": "720p", "video_quality": "high"},
                      work / f"out_{k:03d}.mp4", client=client)
        fixed = work / f"fit_{k:03d}.mp4"                  # back to the exact crop size and the chunk's length
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(got), "-vf", f"scale={w}:{h},fps={tr['fps']:.5f}", "-t",
                        f"{min(chunk_s, tr['dur'] - k * chunk_s):.3f}", "-an", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast",
                        str(fixed)], check=True, timeout=600)
        parts.append(fixed)
    lst = work / "parts.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    joined = work / "replaced_region.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], check=True, timeout=600)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-i", str(joined), "-filter_complex",
                    f"[1:v]format=yuv420p[r];[0:v][r]overlay={x}:{y}:eof_action=pass[v]", "-map", "[v]", "-map", "0:a?", *enc,
                    "-c:a", "copy", str(out)], check=True, timeout=1800)
    return n


def check_image(src: Path, out: Path, t: float, dest: Path) -> None:
    """Before | after at one moment, so the user (and the reviewer) can see it worked without opening the video."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(src), "-ss", f"{t:.2f}", "-i", str(out), "-filter_complex",
                    "[0:v]scale=540:-2[a];[1:v]scale=540:-2[b];[a][b]hstack", "-frames:v", "1", str(dest)], timeout=120)


def build_heads(ctx: Ctx, photo: Path, tr: dict, work: Path) -> tuple[dict, str]:
    """The user's head pictures for the swap: AI poses in the reactor's own angles and expressions when an image model is
    available; else the photo, mirrored when the reactor looks the other way. ({look | None: (head, face box)}, what was used)."""
    import numpy as np
    base = head_from_photo(photo)
    heads = {None: base}
    looks = tr.get("looks") or {}
    poses = match_poses(ctx, photo, tr.get("keys") or {}, work) if looks else {}
    for look, img in poses.items():
        try:
            heads[look] = head_from_photo(img)
        except Exception:
            pass
    used = f"{len(heads) - 1} AI pose(s) of you in the reactor's angles/expressions" if len(heads) > 1 else ""
    sides = {lk[0] for lk in looks.values()} - {"front"}
    if sides and not used:
        mine = photo_facing(ctx, photo)
        hd, (fx, fy, fw, fh) = base
        flipped = (np.ascontiguousarray(hd[:, ::-1]), (hd.shape[1] - fx - fw, fy, fw, fh))
        for side in sides:                                   # mirror the photo toward the side the reactor looks
            heads[(side, "neutral")] = flipped if (mine in FACINGS[:2] and mine != side) else base
        used = f"your photo, mirrored to face the reactor's way (photo looks {mine})"
    return heads, used or "your photo (no image model for new poses)"


@register("replace_reactor", "Put the USER INTO a reaction video IN PLACE OF the person reacting on screen (facecam or talking head): "
          "it finds and tracks the reactor, ignores game/movie characters, and puts the user there at the same spot and size, "
          "matched to the light, moving with the voice; hidden when the reactor leaves. NOT a side avatar. engine: auto (hosted Wan "
          "Animate Replace when a video key is set, realistic, paid per second; else local head replacement, free) | local | hosted. "
          "picture: empty = their photo. Same length and size as the source; writes a before/after check image.",
          {"input": {"type": "string"}, "picture": {"type": "string"}, "engine": {"type": "string"}, "output": {"type": "string"}}, ("input",))
def replace_reactor(ctx: Ctx, input: str, picture: str = "", engine: str = "auto", output: str = "") -> str:
    from .gallery import default_face
    from .avatar import reaction_times
    from ..videogen import engine as video_engine
    src_rel = _in(ctx, input)
    src = ctx.safe_path(src_rel)
    pic = (picture or "").strip()
    if pic.lower() in ("", "me", "my photo", "gallery/me"):
        pic = default_face(ctx.workspace) or ""
    if not pic:
        raise ValueError("no photo of the user in the gallery yet: ask them to add one (gallery_add)")
    photo = ctx.safe_path(_in(ctx, pic))
    stem = re.sub("[^0-9A-Za-z_-]+", "_", src.stem)[:40]
    work = ctx.safe_path(f"edits/{stem}_reactor")
    work.mkdir(parents=True, exist_ok=True)
    tr = analyse(src, ctx=ctx, work=work)
    seen = describe(tr) + (f"; {tr['video']}" if tr.get("video") else "") + f" (found with {tr.get('source', 'face detection')})"
    if not tr.get("center") or tr["present"] < 0.05:
        raise RuntimeError(f"{seen}. Nobody to replace: for a video without a reactor use add_reactions (avatar at the side) instead")
    o = _out(ctx, output or f"exports/{stem}_me.mp4")
    out = ctx.safe_path(o)
    eng = (engine or "auto").lower()
    note, how = "", ""
    if eng in ("auto", "hosted") and video_engine(ctx.cfg):
        try:
            n = render_hosted(ctx.cfg, src, out, tr, photo, work, _enc(ctx))
            how = f"hosted Wan 2.2 Animate Replace ({n} chunks of 10 s on the reactor's region; the rest of the frame untouched)"
        except Exception as e:
            note = f" (hosted engine failed: {str(e)[:160]}; used the local replacement)"
    elif eng == "hosted":
        note = " (no hosted video key: `wb video set KEY` or the Connect tab; used the local replacement)"
    if not how:
        heads, poses = build_heads(ctx, photo, tr, work)
        try:
            reacts = [t for t, _ in reaction_times(ctx, src_rel, tr["dur"])]
        except Exception:
            reacts = []
        used = render_local(src, out, tr, heads, reacts, _enc(ctx))
        how = (f"local head replacement: the reactor's head painted out and your face put on it in {used} frames ({poses}), "
               f"colour-matched to the room, moving with the voice{', popping at ' + str(len(reacts)) + ' big moments' if reacts else ''}")
    mid = next((i / SAMPLE_FPS for i, b in enumerate(tr["boxes"]) if b and i / SAMPLE_FPS > tr["dur"] * 0.3), tr["dur"] / 2)
    chk = ctx.safe_path(f"exports/{stem}_me_check.jpg")
    check_image(src, out, mid, chk)
    if chk.exists():
        ctx.outputs.append(ctx.rel(chk))
    return (f"wrote {o}: {how}. Understood first: {seen}. Same length ({tr['dur']:.0f} s) and size ({tr['W']}x{tr['H']}) as the source, "
            f"audio untouched; before|after: {ctx.rel(chk)}{note}")
