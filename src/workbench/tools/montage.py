"""make_montage: a gaming/action montage of ALL the good moments, in order, with the dead time cut out.

Real complaint (5-min Valorant clip -> "make it 1.5 min of the action"): the old tools either kept ONE window (make_short) or the
whole video (edit_full), so the result had 2 kills and the post-round screen. Now:
1. find every action moment: Gemini watches the whole video (video_brain: kills, kill times, fights, clutches + dead stretches);
   without a Gemini key, the local motion+sound peaks over the whole clip are used instead (weaker, said so in the result).
2. plan: a little build-up before each fight, ~0.6 s after the last kill, dead stretches trimmed off, fights close together
   merged, then the weakest moments dropped until it fits the target length (chronological order kept, nothing padded with junk).
3. render in ONE ffmpeg pass: every piece trimmed from one decode, a white flash on each cut, a zoom punch on each kill,
   gaming grade, animated title, fades, YouTube loudness; NVENC when available."""
from __future__ import annotations
import re
from pathlib import Path
from .base import register, Ctx
from .media import _run, _in, _out, _enc

PRE, POST, MERGE_GAP = 0.4, 0.6, 2.0


def local_events(ctx: Ctx, src: str, dur: float) -> list[dict]:
    """Fallback without Gemini: the strongest motion+sound peaks over the whole video, ~one per 12 s."""
    from . import highlights
    motion, loud = highlights.signals(str(ctx.safe_path(src)))
    sc = highlights.score(motion, loud)
    peaks = highlights.peak_times(sc, max(3, int(dur / 12)), min_gap_s=5.0)
    out = []
    for rank, p in enumerate(sorted(peaks)):
        i = min(len(sc) - 1, int(p / highlights.BIN))
        out.append({"start": max(0.0, p - 3.0), "end": min(dur, p + 1.5), "kills": 0, "kill_times": [p],
                    "label": "action (motion + sound peak)", "hype": max(1, min(10, int(5 + 2 * float(sc[i]))))})
    return out


def words_of(text: str) -> list[str]:
    import re as _re
    return [w for w in _re.findall(r"[a-z0-9]{2,}", (text or "").lower()) if w not in {"the", "and", "with", "on", "in", "of", "a"}]


def _value(e: dict, focus: tuple = ()) -> float:
    """Hype + kills, plus a big bonus when the moment matches what the user asked to focus on (e.g. 'sheriff', 'clutch', 'a site')."""
    label = (e.get("label") or "").lower()
    return e["hype"] + 1.5 * e["kills"] + 8.0 * sum(1 for w in focus if w in label)


def plan(events: list[dict], dead: list[dict], dur: float, target: float, focus: tuple = (), skip: tuple = ()) -> list[dict]:
    """Pieces to keep, in time order. focus = the user's priorities (kept first), skip = what they do not want. Pure (tested)."""
    if skip:
        events = [e for e in events if not any(w in (e.get("label") or "").lower() for w in skip)]
    segs = []
    for e in sorted(events, key=lambda e: e["start"]):
        a, b = max(0.0, e["start"] - PRE), min(dur, e["end"] + POST)
        last_kill = max(e["kill_times"], default=None)
        for d in dead:                                      # never run into a dead stretch (round-end screen, death cam...)
            if d["start"] < b <= d["end"] + 0.01 and (last_kill is None or d["start"] >= last_kill + 0.3):
                b = max(a + 0.8, min(b, d["start"] + 0.3))
            if d["start"] - 0.01 <= a < d["end"] and (not e["kill_times"] or d["end"] <= min(e["kill_times"]) - 0.5):
                a = min(b - 0.8, max(a, d["end"] - 0.3))
        segs.append({**e, "start": a, "end": b, "kill_times": list(e["kill_times"])})
    merged: list[dict] = []
    for s in segs:
        if merged and s["start"] - merged[-1]["end"] <= MERGE_GAP:
            m = merged[-1]
            m["end"] = max(m["end"], s["end"])
            m["kill_times"] += s["kill_times"]
            m["kills"] += s["kills"]
            m["hype"] = max(m["hype"], s["hype"])
            m["label"] = m["label"] if s["label"] in m["label"] else f"{m['label']} + {s['label']}"[:120]
        else:
            merged.append(dict(s))
    keep = list(merged)
    total = lambda xs: sum(x["end"] - x["start"] for x in xs)
    while len(keep) > 1 and total(keep) > target:
        keep.remove(min(keep, key=lambda x: _value(x, focus)))   # drop the weakest moment, keep the order of the rest
    if keep and total(keep) > target:                       # one long fight: keep the part around its kills
        s = keep[0]
        mid = (min(s["kill_times"]) + max(s["kill_times"])) / 2 if s["kill_times"] else (s["start"] + s["end"]) / 2
        a = max(s["start"], min(mid - target / 2, s["end"] - target))
        keep[0] = {**s, "start": a, "end": a + target}
    return sorted(keep, key=lambda s: s["start"])


DEAD_TEXT = re.compile(r"buy\s*phase|round\s*(win|won|loss|lost|over)|spectating|victory|defeat|match\s*point|switching\s*sides|"
                       r"waiting\s*for|warm\s*-?\s*up|press\s+\S+\s+to\s+buy|you\s*died|killed\s*by|eliminated\s*by|respawn|"
                       r"loading|last\s*round|half\s*time|overtime|team\s*(win|lost)|game\s*over", re.I)


def alive_runs(dead_flags: list[bool], step: float, a: float) -> list[tuple[float, float]]:
    """Time ranges (absolute) where no 'dead' screen text was seen. Pure (tested)."""
    runs, cur = [], None
    for i, dead in enumerate(dead_flags):
        t = a + i * step
        if not dead and cur is None:
            cur = t
        elif dead and cur is not None:
            runs.append((cur, t))
            cur = None
    if cur is not None:
        runs.append((cur, a + len(dead_flags) * step))
    return runs


def verify(ctx: Ctx, src: str, segs: list[dict], fps: float = 2.0) -> tuple[list[dict], float]:
    """Read the screen text of every kept second (RapidOCR on this PC): BUY PHASE, ROUND WIN, SPECTATING, VICTORY... are cut,
    even when the model's timestamps were a few seconds off (real: 3 of 13 checked frames showed BUY PHASE)."""
    import subprocess
    import numpy as np
    from .vision_ui import _engine
    try:
        ocr = _engine()
    except Exception:
        return segs, 0.0
    W, H = 800, 450
    out, cut = [], 0.0
    for s in segs:
        a, b = s["start"], s["end"]
        p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-i", str(ctx.safe_path(src)), "-t", f"{b - a:.3f}", "-an", "-vf",
                            f"fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=600)
        frames = np.frombuffer(p.stdout, np.uint8)
        frames = frames[: len(frames) // (W * H * 3) * W * H * 3].reshape(-1, H, W, 3) if len(frames) else []
        flags = []
        for f in frames:
            try:
                res, _ = ocr(f)
            except Exception:
                res = None
            flags.append(bool(res) and bool(DEAD_TEXT.search(" ".join(str(r[1]) for r in res))))
        if not any(flags):
            out.append(s)
            continue
        runs = [(x, min(y, b)) for x, y in alive_runs(flags, 1 / fps, a) if min(y, b) - x >= 1.5]
        kills = s["kill_times"]
        for x, y in runs:                                    # keep the clean parts; a part with a kill always, others if long enough
            k = [t for t in kills if x - 0.3 <= t <= y + 0.3]
            if k or y - x >= 3.0:
                out.append({**s, "start": x, "end": y, "kill_times": k, "kills": len(k) if kills else s["kills"]})
        cut += (b - a) - sum(y - x for x, y in runs)
    return out, cut


def _has_audio(ctx: Ctx, src: str) -> bool:
    out = _run(ctx, ["-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", src], tool="ffprobe")
    return bool(out.strip())


def graph(segs: list[dict], W: int, H: int, vertical: bool, audio: bool, total: float, title_file: str = "",
          font: str = "", grade: bool = True) -> str:
    """The ffmpeg filter_complex for the whole montage (one decode, N trims, concat, look)."""
    n = len(segs)
    base = ("crop='min(iw,ih*9/16)':'min(ih,iw*16/9)'," if vertical else "") + f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    parts = [f"[0:v]split={n}" + "".join(f"[v{i}]" for i in range(n)) if n > 1 else "[0:v]null[v0]"]
    if audio:
        parts.append(f"[0:a]asplit={n}" + "".join(f"[a{i}]" for i in range(n)) if n > 1 else "[0:a]anull[a0]")
    for i, s in enumerate(segs):
        a, b = s["start"], s["end"]
        d = b - a
        kills = [k - a for k in s["kill_times"] if a <= k <= b]
        bumps = "+".join(f"exp(-pow((t-{k:.2f})*4,2))" for k in kills) or "0"
        v = (f"[v{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,{base},"
             f"scale=w='trunc({W}*(1+0.10*({bumps}))/2)*2':h=-2:eval=frame,crop={W}:{H},"
             f"eq=brightness='0.35*exp(-pow(t*12,2))':eval=frame,format=yuv420p[ov{i}]")       # flash on every cut + punch on kills
        parts.append(v)
        if audio:
            parts.append(f"[a{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS,afade=t=in:d=0.04,"
                         f"afade=t=out:st={max(0.0, d - 0.08):.3f}:d=0.08[oa{i}]")
    ins = "".join(f"[ov{i}]" + (f"[oa{i}]" if audio else "") for i in range(n))
    parts.append(f"{ins}concat=n={n}:v=1:a={1 if audio else 0}[cv]" + ("[ca]" if audio else ""))
    look = (["eq=contrast=1.08:saturation=1.28:gamma=0.97", "unsharp=5:5:0.5:5:5:0.0", "vignette=PI/5"] if grade else [])
    if title_file:
        fs = 92 if vertical else 84
        look.append(f"drawtext={f'fontfile={font}:' if font else ''}textfile='{title_file}':fontcolor=white:fontsize={fs}:borderw=6:"
                    "bordercolor=black:x=(w-text_w)/2:y='h*0.1-(1-min(t/0.5,1))*h*0.12':alpha='if(lt(t,2.5),min(t/0.5,1),max(0,1-(t-2.5)/0.5))'")
    look += ["fade=t=in:st=0:d=0.4", f"fade=t=out:st={max(0.0, total - 0.6):.3f}:d=0.6"]
    parts.append("[cv]" + ",".join(look) + "[outv]")
    if audio:
        parts.append(f"[ca]afade=t=out:st={max(0.0, total - 0.6):.3f}:d=0.6,loudnorm=I=-14:TP=-1.5:LRA=11[outa]")
    return ";\n".join(parts)


def _mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


@register("make_montage", "ONE CALL for a gaming/action MONTAGE: watches the WHOLE video (Gemini looks at every second + audio when a "
          "Gemini key is set; else motion+sound), keeps EVERY kill/fight/clutch in order, cuts buy phase, walking, death cam and "
          "round-end screens, fits it to `seconds` (default 90) by dropping the weakest moments, then renders it with a flash on "
          "each cut, zoom punch on each kill, grade, title. Use for: clips, montage, highlights, 'best parts', 'action only', "
          "'1.5 min', trending clip, 'short clips mein', kills. vertical=true for Shorts/Reels/TikTok. Saved in exports/.",
          {"input": {"type": "string"}, "seconds": {"type": "number"}, "output": {"type": "string"}, "title": {"type": "string"},
           "vertical": {"type": "boolean"}, "game": {"type": "string"}, "grade": {"type": "boolean"},
           "focus": {"type": "string"}, "skip": {"type": "string"}}, ("input",))
def make_montage(ctx: Ctx, input: str, seconds: float = 90, output: str = "", title: str = "", vertical: bool = False,
                 game: str = "", grade: bool = True, focus: str = "", skip: str = "") -> str:
    from .video_ai import _duration, _font, asked
    from .. import video_brain
    vertical = bool(vertical) and asked(ctx, "vertical")
    src = _in(ctx, input)
    dur = _duration(ctx, src)
    target = max(5.0, min(float(seconds or 90), dur))
    stem = re.sub("[^0-9A-Za-z_-]+", "_", Path(input).stem)[:40]
    work = ctx.safe_path(f"edits/{stem}")
    work.parent.mkdir(parents=True, exist_ok=True)
    note, info = "", None
    try:                                                     # any provider: native video (Gemini) or frame sheets (all others, local too)
        info, why = video_brain.analyse_best(ctx.cfg, ctx.safe_path(src), work, dur, game)
        note = f" ({why})" if why and not (info and info.get("events")) else ""
    except Exception as e:                                   # no internet / quota: still make a montage, and say how
        note = f" (video analysis failed: {str(e)[:120]}; used motion+sound instead)"
    if info and info["events"]:
        src_kind = "watched all" if info.get("source") == "gemini" else "read 1 frame per second of all"
        events, dead, how = info["events"], info["dead"], f"{info.get('model', 'the vision model')} {src_kind} {dur:.0f} s"
    else:
        events, dead = local_events(ctx, src, dur), []
        how = "motion+sound peaks (a vision model could not read the video; connect a stronger model in the Connect tab)"
    if info and info.get("missed"):                         # parts Gemini could not look at: local peaks fill them
        loc = local_events(ctx, src, dur)
        events = sorted(events + [e for e in loc if any(a <= e["start"] < b for a, b in info["missed"])], key=lambda e: e["start"])
        how += f"; {len(info['missed'])} busy part(s) filled with motion+sound"
    fw, sw = tuple(words_of(focus)), tuple(words_of(skip))
    segs = plan(events, dead, dur, target * 1.35, fw, sw)    # headroom: the screen check below removes some seconds
    dropped = len(plan(events, dead, dur, 10 ** 6, (), sw)) - len(segs)
    if not segs:
        raise RuntimeError("no action moments found in this video")
    segs, cleaned = verify(ctx, src, segs)                   # every kept second checked for buy phase / round end / spectating text
    if not segs:
        raise RuntimeError("every candidate moment showed a menu, buy phase or round-end screen")
    while len(segs) > 1 and sum(s["end"] - s["start"] for s in segs) > target:   # now fit the length
        segs.remove(min(segs, key=lambda x: _value(x, fw)))
        dropped += 1
    total = sum(s["end"] - s["start"] for s in segs)
    W, H = (1080, 1920) if vertical else (1920, 1080)
    tfile = ""
    if title.strip():
        tf = work.with_suffix(".title.txt")
        tf.write_text(title.strip()[:60], encoding="utf-8")
        tfile = ctx.rel(tf).replace(chr(92), "/")
    audio = _has_audio(ctx, src)
    gf = work.with_suffix(".montage.txt")
    gf.write_text(graph(segs, W, H, vertical, audio, total, tfile, _font(), grade), encoding="utf-8")
    o = _out(ctx, output or f"exports/{stem}_montage{'_9x16' if vertical else ''}.mp4")
    rest = ["-map", "[outv]", *(["-map", "[outa]"] if audio else []), *_enc(ctx), *(["-c:a", "aac", "-b:a", "192k"] if audio else []), o]
    try:                                                     # ffmpeg 7.1+: '-/filter_complex FILE'; ffmpeg 8 dropped -filter_complex_script
        _run(ctx, ["-y", "-i", src, "-/filter_complex", ctx.rel(gf), *rest])
    except RuntimeError as e:
        if "Unrecognized option" not in str(e) and "Option not found" not in str(e):
            raise
        _run(ctx, ["-y", "-i", src, "-filter_complex_script", ctx.rel(gf), *rest])
    import json
    at, moments = 0.0, []                                    # where each moment sits IN THE MONTAGE (chapters, thumbnail frame)
    for s in segs:
        moments.append({"at": round(at, 2), "len": round(s["end"] - s["start"], 2), "label": s["label"], "kills": s["kills"],
                        "hype": s["hype"], "kill_at": [round(at + k - s["start"], 2) for k in s["kill_times"]]})
        at += s["end"] - s["start"]
    ctx.safe_path(o).with_suffix(".moments.json").write_text(json.dumps({"game": (info or {}).get("game", game), "moments": moments},
                                                                         indent=1), encoding="utf-8")
    kills = sum(s["kills"] for s in segs)
    found_kills = sum(e["kills"] for e in events)
    lines = "\n".join(f"  {_mmss(s['start'])}-{_mmss(s['end'])} ({s['end'] - s['start']:.0f} s) {s['label']}"
                      + (f" [{s['kills']}k]" if s["kills"] else "") for s in segs)
    return (f"wrote {o}: montage {total:.0f} s from {dur:.0f} s{', 9:16' if vertical else ', 16:9'}, {len(segs)} moments in order"
            f"{f', {kills} of {found_kills} kills' if found_kills else ''}; cut: dead time"
            f"{f' ({len(dead)} dead stretches: ' + ', '.join(sorted({d['what'] for d in dead if d['what']}))[:120] + ')' if dead else ''}"
            f"{f', {dropped} weaker moments to fit {target:.0f} s' if dropped > 0 else ''}"
            f"{f'; {cleaned:.0f} s more removed after reading the screen (buy phase / round end / spectating text)' if cleaned >= 0.5 else ''}"
            f". Found by: {how}{note}."
            f"{f' Focus kept first: {focus}.' if focus else ''}{f' Skipped: {skip}.' if skip else ''}\nKept:\n{lines}")
