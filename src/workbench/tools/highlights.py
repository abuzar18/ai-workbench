"""Find the BEST moments of a video instead of guessing: motion + loudness over the whole clip, then the vision model looks at
frames of the top candidates and says what happens. Used by make_short(auto=true) and by the editor to SUGGEST cuts.

Signals (one fast ffmpeg pass each, tiny frames, GPU decoding when available):
- motion: mean absolute difference between 64x36 grey frames at 4 fps (fights, flicks, explosions, fast camera)
- sound: RMS loudness at 8 kHz (gunfire, shouts, music drops)
Score per 0.5 s = 0.5*z(motion) + 0.5*z(sound) (+ a bonus for short loud spikes); best non-overlapping windows of the asked
length win; the vision model (cheap: 3 small frames per candidate) re-ranks them and describes each."""
from __future__ import annotations
import json
import re
import subprocess
from pathlib import Path
from .base import register, Ctx
from .media import _in, _run

BIN = 0.5          # seconds per score bin
FPS = 4            # motion samples per second


def _pipe(cmd: list[str], timeout: int = 900) -> bytes:
    p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    if p.returncode != 0 and not p.stdout:
        raise RuntimeError(p.stderr.decode("utf-8", "replace")[-400:])
    return p.stdout


def signals(path: str) -> tuple["object", "object"]:
    """(motion, loudness) arrays, one value per BIN seconds."""
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:                         # video and audio decoded at the same time (was one after the other)
        fut_v = ex.submit(_pipe, ["ffmpeg", "-v", "error", "-threads", "0", "-i", path, "-an", "-vf",
                                  f"fps={FPS},scale=64:36:flags=fast_bilinear,format=gray", "-f", "rawvideo", "-"])
        fut_a = ex.submit(_pipe, ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"])
        raw = fut_v.result()
        try:
            pcm_raw = fut_a.result()
        except RuntimeError:                                  # no audio track
            pcm_raw = b""
    fr = np.frombuffer(raw, np.uint8)
    fr = fr[: len(fr) // (64 * 36) * 64 * 36].reshape(-1, 36, 64).astype(np.float32)
    diff = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2)) if len(fr) > 1 else np.zeros(1, np.float32)
    per = int(FPS * BIN)
    motion = diff[: len(diff) // per * per].reshape(-1, per).mean(axis=1) if len(diff) >= per else diff
    pcm = np.frombuffer(pcm_raw[: len(pcm_raw) // 2 * 2], np.int16).astype(np.float32) / 32768
    n = int(8000 * BIN)
    loud = np.sqrt((pcm[: len(pcm) // n * n].reshape(-1, n) ** 2).mean(axis=1)) if len(pcm) >= n else np.zeros_like(motion)
    m = min(len(motion), len(loud)) or max(len(motion), len(loud))
    motion = motion[:m] if len(motion) >= m else np.pad(motion, (0, m - len(motion)))
    loud = loud[:m] if len(loud) >= m else np.pad(loud, (0, m - len(loud)))
    return motion, loud


def score(motion, loud):
    import numpy as np
    def z(x):
        s = x.std()
        return (x - x.mean()) / s if s > 1e-9 else x * 0
    spikes = np.maximum(0, loud - np.convolve(loud, np.ones(9) / 9, mode="same"))     # sudden sounds (shots, shouts)
    return 0.5 * z(motion) + 0.5 * z(loud) + 0.5 * z(spikes)


def peak_times(sc, n: int = 8, min_gap_s: float = 8.0, skip_s: float = 2.0) -> list[float]:
    """The n strongest moments (seconds), at least min_gap_s apart: where the full-length edit puts its zoom punches and flashes."""
    import numpy as np
    order = np.argsort(sc)[::-1]
    out: list[float] = []
    for i in order:
        t = float(i) * BIN
        if t < skip_s or sc[i] <= 0.5:
            continue
        if all(abs(t - p) >= min_gap_s for p in out):
            out.append(t)
        if len(out) >= n:
            break
    return sorted(out)


def best_windows(sc, seconds: float, count: int = 3) -> list[tuple[float, float, float, float]]:
    """Top `count` non-overlapping windows: (start, end, mean score, peak time)."""
    import numpy as np
    L = max(1, int(round(seconds / BIN)))
    if len(sc) <= L:
        pk = float(np.argmax(sc)) * BIN if len(sc) else 0.0
        return [(0.0, len(sc) * BIN, float(sc.mean()) if len(sc) else 0.0, pk)]
    run = np.convolve(sc, np.ones(L) / L, mode="valid")
    taken = np.zeros(len(sc), bool)
    out = []
    for i in np.argsort(run)[::-1]:
        if taken[i:i + L].any():
            continue
        taken[max(0, i - L // 2): i + L + L // 2] = True
        pk = i + int(np.argmax(sc[i:i + L]))
        out.append((i * BIN, (i + L) * BIN, float(run[i]), pk * BIN))
        if len(out) >= count:
            break
    return out


def _look(ctx: Ctx, src: str, a: float, b: float, k: int) -> dict:
    """Vision model on 3 frames of the window: what happens + a 1-10 'would people watch this' score."""
    frames = []
    for j, t in enumerate((a + (b - a) * 0.2, (a + b) / 2, a + (b - a) * 0.8)):
        f = ctx.safe_path(f"edits/_hl/{Path(src).stem[:30]}_{k}_{j}.jpg")
        f.parent.mkdir(parents=True, exist_ok=True)
        _run(ctx, ["-y", "-v", "error", "-ss", f"{t:.2f}", "-i", src, "-frames:v", "1", "-vf", "scale=640:-2", str(ctx.rel(f))])
        frames.append(f)
    q = ("Three frames from one moment of a video (in order). Rate 1-10 how exciting/watchable this moment is for a "
         "short video (action, kills, funny, surprising, emotional; menus/loading/idle = low). Return JSON only: "
         '{"score": n, "what": "one short sentence of what happens"}')
    schema = {"type": "object", "properties": {"score": {"type": "integer", "minimum": 1, "maximum": 10}, "what": {"type": "string"}},
              "required": ["score", "what"]}
    try:
        raw = ctx.llm.vision(q, [str(f) for f in frames], json_mode=True, schema=schema)     # forced shape (Ollama structured output)
    except TypeError:
        raw = ctx.llm.vision(q, [str(f) for f in frames])
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        d = json.loads(m.group(0)) if m else {}
        return {"score": max(0.0, min(float(d.get("score", 0)), 10.0)), "what": str(d.get("what", ""))[:160]}
    except (ValueError, json.JSONDecodeError):
        return {"score": 0.0, "what": ""}


def find(ctx: Ctx, input: str, seconds: float = 15, count: int = 3, look: bool = True) -> list[dict]:
    src = _in(ctx, input)
    motion, loud = signals(str(ctx.safe_path(src)))
    sc = score(motion, loud)
    want = max(1, min(int(count), 6))
    wins = best_windows(sc, max(2.0, float(seconds)), want + 4 if look and ctx.llm is not None else want)   # the eyes check 4 extra
    rows = [{"start": round(a, 1), "end": round(b, 1), "signal": round(s, 2), "peak": round(p, 1), "what": "", "vision": None}
            for a, b, s, p in wins]
    if look and ctx.llm is not None:
        from concurrent.futures import ThreadPoolExecutor

        def one(k: int, r: dict) -> None:
            try:
                v = _look(ctx, src, r["start"], r["end"], k)
                r["vision"], r["what"] = v["score"], v["what"]
            except Exception:
                pass
        with ThreadPoolExecutor(min(4, len(rows) or 1)) as ex:     # Ollama serves these side by side (OLLAMA_NUM_PARALLEL): GPU busy
            list(ex.map(lambda kr: one(*kr), enumerate(rows)))
        sig = [r["signal"] for r in rows]
        lo, hi = min(sig), max(sig)
        for r in rows:      # what the model SEES decides (menus/buy phase move a lot but are boring); motion+sound only breaks ties
            r["rank"] = (r["vision"] or 0) + ((r["signal"] - lo) / (hi - lo) if hi > lo else 1.0)
        rows.sort(key=lambda r: -r["rank"])
    return rows[:want]


@register("find_highlights", "Analyse the WHOLE video and find its best moments (motion + sound over every second, then the vision "
          "model looks at the top candidates and says what happens). Returns ranked windows with start/end, the peak second and a "
          "description. Use it BEFORE cutting when the user did not give exact times, and to SUGGEST options ('best 3 moments').",
          {"input": {"type": "string"}, "seconds": {"type": "number"}, "count": {"type": "integer"}, "look": {"type": "boolean"}},
          ("input",))
def find_highlights(ctx: Ctx, input: str, seconds: float = 15, count: int = 3, look: bool = True) -> str:
    rows = find(ctx, input, seconds, count, look)
    lines = [f"{i}. {r['start']:.1f}-{r['end']:.1f} s (peak {r['peak']:.1f} s; motion+sound {r['signal']:+.2f}"
             + (f"; looks {r['vision']:.0f}/10: {r['what']}" if r["vision"] is not None else "") + ")"
             for i, r in enumerate(rows, 1)]
    seen = [r["vision"] for r in rows if r["vision"] is not None]
    weak = (f"\nNOTE: every candidate looks weak (best {max(seen):.0f}/10). Tell the user honestly and suggest a better part, a "
            "montage of the best seconds, or a commentary angle." if seen and max(seen) <= 4 else "")
    return "Best moments, best first:\n" + "\n".join(lines) + weak + ("\nUse make_short(input, start=..., end=..., peak=...) on the best one, "
                                                                "or tell the user the options.")
