"""The user's photo as an edited, REACTING avatar in their videos (instead of a static circle bubble).

make_avatar: cut the person out of the photo (rembg, local) and style it: cartoon / comic / gaming (neon outline) / real (just
the cut-out). With an image model available (Gemini image editing when the key's quota allows, else ComfyUI) it also makes NEW
poses and expressions of the same person (shocked, laughing, pointing, facepalm, hands on head...). Saved in gallery/me/avatars/
(never replaces the real photo used as the default face).

add_reactions: the avatar sits at the side of the video and REACTS: it pops in and bounces on every kill/highlight (the montage's
moments.json, else the loudest action peaks), shakes on multi-kills, shows a reaction word ("CLUTCH!", "NO WAY!", "EZ"), switches
pose per reaction when there are several, bobs while someone talks, and breathes gently the rest of the time."""
from __future__ import annotations
import json
import random
import re
from pathlib import Path
from .base import register, Ctx
from .media import _run, _in, _out, _enc

STYLES = ("cartoon", "gaming", "comic", "real")
POSES = ("shocked face, both hands on head", "laughing hard, pointing at the viewer", "hyped, fist pump", "facepalm, embarrassed",
         "cool smirk, thumbs up")
REACTIONS = {1: ["NICE!", "CLEAN", "EZ", "ONE TAP"], 2: ["DOUBLE!", "NO WAY!", "SHEESH"], 3: ["TRIPLE!", "CLUTCH!", "INSANE!"],
             4: ["QUADRA!", "UNREAL!"], 5: ["ACE!!", "LEGENDARY"]}


def _cutout(src: Path):
    """RGBA person cut-out (rembg, small u2netp model ~5 MB, CPU). Falls back to the full photo when rembg is unavailable."""
    from PIL import Image
    img = Image.open(src).convert("RGBA")
    try:
        from ..deps import ensure
        rembg = ensure("rembg", "rembg[cpu]")
        sess = rembg.new_session("u2netp")
        out = rembg.remove(img, session=sess)
        bbox = out.getchannel("A").point(lambda a: 255 if a > 20 else 0).getbbox()
        return (out.crop(bbox) if bbox else out), True
    except Exception:
        return img, False


def stylize(img, style: str):
    """Local styles with OpenCV (no model needed). img: RGBA PIL. Pure function on pixels (tested)."""
    import cv2
    import numpy as np
    from PIL import Image
    a = np.array(img.convert("RGBA"))
    rgb, alpha = cv2.cvtColor(a[..., :3], cv2.COLOR_RGB2BGR), a[..., 3]
    s = (style or "cartoon").lower()
    if s in ("cartoon", "gaming"):
        col = rgb
        for _ in range(2):
            col = cv2.bilateralFilter(col, 9, 120, 120)
        z = col.reshape(-1, 3).astype(np.float32)
        k = 9
        _, lab, cen = cv2.kmeans(z, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1.0), 2, cv2.KMEANS_PP_CENTERS)
        col = cen.astype(np.uint8)[lab.flatten()].reshape(col.shape)
        g = cv2.medianBlur(cv2.cvtColor(cv2.bilateralFilter(rgb, 9, 80, 80), cv2.COLOR_BGR2GRAY), 9)
        edges = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, 8)
        edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))     # no speckles on the skin, clean ink lines
        rgb = cv2.bitwise_and(col, col, mask=edges)
        hsv = cv2.cvtColor(rgb, cv2.COLOR_BGR2HSV).astype(np.float32)
        hsv[..., 1] = np.clip(hsv[..., 1] * (1.45 if s == "gaming" else 1.25), 0, 255)
        rgb = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
    elif s == "comic":
        rgb = cv2.stylization(rgb, sigma_s=60, sigma_r=0.45)
    out = np.dstack([cv2.cvtColor(rgb, cv2.COLOR_BGR2RGB), alpha])
    if s in ("gaming", "cartoon") and alpha.min() < 128:           # glowing outline around the cut-out
        pad = max(6, out.shape[1] // 40)
        out = np.pad(out, ((pad, pad), (pad, pad), (0, 0)))
        al = out[..., 3]
        ring = cv2.dilate(al, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (pad * 2 - 1, pad * 2 - 1))) > 40
        ring &= al < 40
        color = (0, 240, 255) if s == "gaming" else (255, 255, 255)
        out[ring, :3] = color
        out[ring, 3] = 255
    return Image.fromarray(out, "RGBA")


def _ai_pose(ctx: Ctx, photo: Path, style: str, pose: str, out: Path) -> bool:
    """A NEW pose/expression of the same person with an image model (Gemini image editing). False when none is available."""
    import base64
    import httpx
    from .. import cloud
    from ..imagegen import MODELS, API
    s = cloud.settings(ctx.cfg)
    if s["provider"] != "gemini" or not s["key"]:
        return False
    prompt = (f"Edit this photo: the SAME person (keep the face identity, skin tone, hair, beard) as a {style} style YouTube gaming "
              f"avatar, upper body, {pose}, expressive hands visible, bold clean lines, plain pure white background, no text.")
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(photo.read_bytes()).decode()}},
                                    {"text": prompt}]}], "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}
    for m in MODELS:
        try:
            r = httpx.post(f"{API}/models/{m}:generateContent", headers={"x-goog-api-key": s["key"]}, json=body, timeout=120)
        except httpx.HTTPError:
            continue
        if r.status_code != 200:
            continue
        for p in r.json().get("candidates", [{}])[0].get("content", {}).get("parts", []):
            data = (p.get("inlineData") or p.get("inline_data") or {}).get("data")
            if data:
                out.write_bytes(base64.b64decode(data))
                return True
    return False


@register("make_avatar", "Turn the user's photo into an edited AVATAR for their videos: cut out of the background and styled "
          "(style: cartoon | gaming (neon outline) | comic | real). poses=N also makes N NEW poses/expressions of the same person "
          "(shocked, laughing, pointing, facepalm...) when an image model is available. picture: empty = their photo (gallery/me). "
          "Saved in gallery/me/avatars/. Then use add_reactions to put it in a video.",
          {"picture": {"type": "string"}, "style": {"type": "string"}, "poses": {"type": "integer"}}, ())
def make_avatar(ctx: Ctx, picture: str = "", style: str = "gaming", poses: int = 3) -> str:
    from .gallery import default_face
    pic = (picture or "").strip()
    if pic.lower() in ("", "me", "my photo", "gallery/me"):
        pic = default_face(ctx.workspace) or ""
    if not pic:
        raise ValueError("no photo of the user in the gallery yet: ask them to add one (gallery_add)")
    src = ctx.safe_path(_in(ctx, pic))
    style = style.lower() if (style or "").lower() in STYLES else "gaming"
    d = ctx.safe_path("gallery/me/avatars")
    d.mkdir(parents=True, exist_ok=True)
    cut, ok = _cutout(src)
    base = d / f"avatar_{style}.png"
    stylize(cut, style).save(base)
    made, ai = [ctx.rel(base)], 0
    for i, pose in enumerate(POSES[: max(0, min(int(poses or 0), len(POSES)))]):
        raw = d / f"pose{i + 1}_raw.png"
        if _ai_pose(ctx, src, style, pose, raw):
            c, _ = _cutout(raw)
            q = d / f"avatar_{style}_pose{i + 1}.png"
            c.save(q)
            made.append(ctx.rel(q))
            ai += 1
    for f in made:
        ctx.outputs.append(f)
    return (f"wrote {', '.join(made)}: {style} avatar{' cut out of the background' if ok else ' (background NOT removed: rembg missing)'}"
            f"{f', {ai} new AI poses' if ai else (', no new poses (no image model available: Gemini image quota or a ComfyUI model needed)' if poses else '')}."
            " Next: add_reactions(input=<video>) puts it in the video, reacting to every kill.")


def reaction_times(ctx: Ctx, src: str, dur: float) -> list[tuple[float, int]]:
    """(time, kills) for every reaction: the montage's kill list when the video is a montage, else the loudest action peaks."""
    side = ctx.safe_path(src).with_suffix(".moments.json")
    if side.exists():
        out = []
        for m in json.loads(side.read_text(encoding="utf-8")).get("moments", []):
            ks = m.get("kill_at") or [m["at"] + m["len"] * 0.6]
            out.append((ks[-1], max(1, len(ks))))                     # react once per fight, on its last kill
        return [(t, k) for t, k in out if 0.5 < t < dur - 0.5]
    from . import highlights
    motion, loud = highlights.signals(str(ctx.safe_path(src)))
    return [(p, 1) for p in sorted(highlights.peak_times(highlights.score(motion, loud), max(2, int(dur / 15)), min_gap_s=6.0))]


def reaction_graph(n_poses: int, times: list[tuple[float, int]], W: int, size: int, side: str, words: list[str], font: str,
                   wfiles: list[str]) -> str:
    """The ffmpeg graph: avatar(s) bottom-left/right, pop+bounce+shake at each reaction, a reaction word, breathing idle. Pure."""
    bump = "+".join(f"exp(-pow((t-{t:.2f})*3.2,2))" for t, _ in times) or "0"
    shake = "+".join(f"{min(k, 4)}*exp(-pow((t-{t:.2f})*4,2))" for t, k in times if k >= 2) or "0"
    x = f"{W // 40}" if side == "left" else f"W-w-{W // 40}"
    parts, last = [], "[0:v]"
    for i in range(n_poses):
        mine = [(t, k) for j, (t, k) in enumerate(times) if j % n_poses == i]
        if n_poses > 1 and not mine:
            continue
        en = "1" if n_poses == 1 else "+".join(f"between(t,{t - 1.2:.2f},{t + 1.6:.2f})" for t, _ in mine)
        if n_poses > 1 and i == 0:                                     # pose 1 is also the idle pose between reactions
            others = [t for j, (t, _) in enumerate(times) if j % n_poses != 0]
            en = "not(" + ("+".join(f"between(t,{t - 1.2:.2f},{t + 1.6:.2f})" for t in others) or "0") + ")"
        parts.append(f"[{i + 1}:v]format=rgba,scale=w='{size}*(1+0.02*sin(t*2.4)+0.22*({bump}))':h=-1:eval=frame[a{i}]")
        parts.append(f"{last}[a{i}]overlay=x='{x}+6*sin(t*55)*({shake})':y='H-h-{W // 60}':eval=frame:enable='{en}'[o{i}]")
        last = f"[o{i}]"
    v = last
    for j, ((t, _), wf) in enumerate(zip(times, wfiles)):
        parts.append(f"{v}drawtext={f'fontfile={font}:' if font else ''}textfile='{wf}':fontcolor=yellow:fontsize={int(W / 22)}:"
                     f"borderw=6:bordercolor=black:x={'w*0.06' if side == 'left' else 'w-text_w-w*0.06'}:y=h*0.52:"
                     f"alpha='max(0,1-abs(t-{t + 0.35:.2f})/0.9)':enable='between(t,{t - 0.6:.2f},{t + 1.3:.2f})'[w{j}]")
        v = f"[w{j}]"
    parts.append(f"{v}null[v]")
    return ";\n".join(parts)


@register("add_reactions", "Put the user's AVATAR (from make_avatar; made automatically if missing) at the side of a video, REACTING: "
          "pops in and bounces on every kill/highlight, shakes on multi-kills, shows a reaction word (CLUTCH!, NO WAY!), switches "
          "poses, breathes in between. Best on a make_montage result (uses its kill list). side: left|right. Saved in exports/.",
          {"input": {"type": "string"}, "output": {"type": "string"}, "style": {"type": "string"}, "side": {"type": "string"},
           "size": {"type": "number"}}, ("input",))
def add_reactions(ctx: Ctx, input: str, output: str = "", style: str = "gaming", side: str = "left", size: float = 0.22) -> str:
    from .video_ai import _duration, _width, _font
    src = _in(ctx, input)
    dur, W = _duration(ctx, src), _width(ctx, src)
    d = ctx.safe_path("gallery/me/avatars")
    style = style.lower() if (style or "").lower() in STYLES else "gaming"
    pics = sorted(d.glob(f"avatar_{style}*.png")) if d.exists() else []
    note = ""
    if not pics:
        made = make_avatar(ctx, style=style, poses=3)
        note = " (avatar made first: " + made.split(": ", 1)[-1].split(" Next:")[0] + ")"
        pics = sorted(d.glob(f"avatar_{style}*.png"))
    times = reaction_times(ctx, src, dur)
    rnd = random.Random(len(times))
    words = [rnd.choice(REACTIONS[min(5, k)]) for _, k in times]
    stem = re.sub("[^0-9A-Za-z_-]+", "_", Path(src).stem)[:40]
    work = ctx.safe_path(f"edits/{stem}_react")
    work.mkdir(parents=True, exist_ok=True)
    wfiles = []
    for i, w in enumerate(words):
        f = work / f"w{i}.txt"
        f.write_text(w, encoding="utf-8")
        wfiles.append(ctx.rel(f).replace(chr(92), "/"))
    side = "right" if (side or "").lower().startswith("r") else "left"
    sz = max(120, int(W * max(0.1, min(float(size or 0.22), 0.4))))
    g = work / "graph.txt"
    g.write_text(reaction_graph(len(pics), times, W, sz, side, words, _font(), wfiles), encoding="utf-8")
    o = _out(ctx, output or f"exports/{stem}_react.mp4")
    ins = [x for p in pics for x in ("-loop", "1", "-i", ctx.rel(p))]
    rest = ["-map", "[v]", "-map", "0:a?", "-shortest", *_enc(ctx), "-c:a", "copy", o]
    try:
        _run(ctx, ["-y", "-i", src, *ins, "-/filter_complex", ctx.rel(g), *rest])
    except RuntimeError as e:
        if "Unrecognized option" not in str(e) and "Option not found" not in str(e):
            raise
        _run(ctx, ["-y", "-i", src, *ins, "-filter_complex_script", ctx.rel(g), *rest])
    side_json = ctx.safe_path(src).with_suffix(".moments.json")
    if side_json.exists():                                       # keep chapters / thumbnail info for publish_pack
        ctx.safe_path(o).with_suffix(".moments.json").write_text(side_json.read_text(encoding="utf-8"), encoding="utf-8")
    when = ", ".join(f"{int(t) // 60}:{int(t) % 60:02d} {w}" for (t, _), w in zip(times, words))
    return (f"wrote {o}: your {style} avatar ({len(pics)} pose{'s' if len(pics) > 1 else ''}) on the {side}, reacting {len(times)} times: "
            f"{when}{note}")
