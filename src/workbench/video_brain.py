"""Watch a WHOLE video with Gemini and get every action moment + every dead stretch, with timestamps.

Why: the local signal analysis (motion + loudness) and 3 frames per candidate cannot tell a kill from walking around, so a real
edit kept 2 kills of a 5-minute Valorant clip plus the post-round screen. Gemini takes the video itself (1 frame per second + the
audio track, per Google's video-understanding docs) and can say "kill at 1:42, 3k at 2:10, round-end screen 2:20-2:31".

Steps: a small proxy (360p, 10 fps, mono audio: same timeline, ~10-20 MB for 5 min) -> Files API resumable upload -> wait until
ACTIVE -> generateContent (JSON) -> delete the uploaded file. Results are cached next to the edit (edits/<stem>.events.json), so
"now make it 60 s" or "make it vertical" reuses them without another upload.
Needs a Gemini key in the cloud settings (cloud.py); returns None otherwise, and the caller falls back to local signals."""
from __future__ import annotations
import json
import re
import subprocess
import time
from pathlib import Path
import httpx
from .config import Config

API = "https://generativelanguage.googleapis.com"
BUDGET_S = 150          # worth waiting a little for a stronger model before the light one (real: 7 min of waiting gained nothing)
_SKIP: dict[str, float] = {}   # model -> skip until (over quota: 1 h, busy/timeout: 10 min), shared by all windows of a run
NOT_MINE = re.compile(r"spectat|died|death|dies|killed by|replay|kill ?cam|teammate'?s? (kill|play)", re.I)

PROMPT = """You are a professional {game}montage editor. Watch the ENTIRE video, every second, with the audio.
List EVERY action moment OF THE RECORDING PLAYER (first-person view: the player holding the gun), in time order, as JSON.
NOT action: spectating a teammate after dying, the death/kill cam, replays, the player's own death. Action = a kill (kill banner/icon in the centre or killfeed entry at the top
right, kill sound, enemy drops), a multi-kill, a clutch, a fight (trading shots with a visible enemy), a spike plant/defuse under
pressure, an ability play that wins a fight, or a funny/fail moment. For each moment:
- start: seconds, 1.5-3 s BEFORE the first shot or peek of that fight (the build-up, not the walk there)
- end: seconds, about 1 s after the last kill of that fight. NEVER include the round-end banner, scoreboard, death cam or walking after.
- kill_times: the second of EACH kill in it (empty if none)
- kills: how many kills, label: 3-8 words ("2k with Vandal on A site"), hype: 1-10 (10 = ace/clutch/insane flick)
Also list DEAD stretches the editor must cut: buy phase/menus, walking/rotating with no enemy, waiting, death cam/spectating
teammates, round-end banners and scoreboard, post-round loitering, loading screens.
Times are seconds from the start of THIS video (it is {dur:.0f} s long). Be exact; do not merge separate fights; miss nothing.
Return ONLY: {{"game": "...", "events": [{{"start": 0, "end": 0, "kills": 0, "kill_times": [], "label": "", "hype": 0}}],
"dead": [{{"start": 0, "end": 0, "what": ""}}], "summary": "one line"}}"""


def _key(cfg: Config) -> tuple[str, list[str]] | None:
    """(api key, models best-first) when a Gemini key is saved (even if the cloud brain is switched to another provider)."""
    from . import cloud
    s = cloud.settings(cfg)
    if s["provider"] == "gemini" and s["key"]:                   # the strongest first: one careful look per video pays off
        chain = cloud.BEST["gemini"]
        return s["key"], list(dict.fromkeys([*chain, *cloud.FALLBACK["gemini"]]))
    import os
    k = os.environ.get("GEMINI_API_KEY", "")
    return (k, list(cloud.FALLBACK["gemini"])) if k else None


def make_proxy(src: Path, out: Path) -> Path:
    """Same timeline, tiny: 360p 10 fps + mono 64k audio (Gemini samples 1 fps anyway; the audio carries the shots and kill sounds)."""
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", "scale=-2:360,fps=10", "-c:v", "libx264", "-preset",
                        "veryfast", "-crf", "30", "-c:a", "aac", "-b:a", "64k", "-ac", "1", str(out)], capture_output=True, text=True,
                       timeout=1800)
    if r.returncode != 0:
        raise RuntimeError("proxy failed: " + r.stderr[-300:])
    return out


def upload(key: str, path: Path, http: httpx.Client) -> dict:
    size = path.stat().st_size
    r = http.post(f"{API}/upload/v1beta/files", headers={"x-goog-api-key": key, "X-Goog-Upload-Protocol": "resumable",
                  "X-Goog-Upload-Command": "start", "X-Goog-Upload-Header-Content-Length": str(size),
                  "X-Goog-Upload-Header-Content-Type": "video/mp4", "Content-Type": "application/json"},
                  json={"file": {"display_name": path.stem[:60]}})
    r.raise_for_status()
    url = r.headers.get("x-goog-upload-url")
    if not url:
        raise RuntimeError("Gemini upload: no upload URL returned")
    r = http.post(url, headers={"Content-Length": str(size), "X-Goog-Upload-Offset": "0", "X-Goog-Upload-Command": "upload, finalize"},
                  content=path.read_bytes())
    r.raise_for_status()
    f = r.json()["file"]
    end = time.time() + 300
    while f.get("state") not in ("ACTIVE", "FAILED") and time.time() < end:
        time.sleep(3)
        f = http.get(f"{API}/v1beta/{f['name']}", headers={"x-goog-api-key": key}).json()
    if f.get("state") != "ACTIVE":
        raise RuntimeError(f"Gemini could not process the video (state {f.get('state')})")
    return f


def ask_video(key: str, models: list[str], f: dict, prompt: str, http: httpx.Client,
              window: tuple[float, float] | None = None, fps: float = 0) -> tuple[dict, str]:
    """One question about the uploaded video; window = (start, end) seconds and fps = frames per second Gemini looks at
    (videoMetadata: Google's docs allow fps up to 24 and clipping a part of the file)."""
    part: dict = {"file_data": {"mime_type": f.get("mimeType", "video/mp4"), "file_uri": f["uri"]}}
    meta = {}
    if window:
        meta |= {"startOffset": f"{window[0]:.1f}s", "endOffset": f"{window[1]:.1f}s"}
    if fps:
        meta["fps"] = fps
    if meta:
        part["videoMetadata"] = meta
    body = {"contents": [{"parts": [part, {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2}}
    last, t0 = "", time.time()
    for i, m in enumerate(models):
        final = i == len(models) - 1
        if not final and (time.time() - t0 > BUDGET_S or _SKIP.get(m, 0) > time.time()):   # waited enough / known busy
            continue
        r = None
        for attempt in range(3):
            try:
                r = http.post(f"{API}/v1beta/models/{m}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=240)
            except httpx.TimeoutException:
                r = None
                last = f"{m}: no answer in 240 s"
                _SKIP[m] = time.time() + 600
                break
            if r.status_code in (503, 500) and attempt < 2 and not final:   # 'high demand' is often gone in seconds
                time.sleep(8 * (attempt + 1))
                continue
            break
        if r is None:
            continue
        if r.status_code in (429, 503, 404, 500):                 # over quota / still busy / retired: next model
            last = f"{m}: {r.status_code}"
            _SKIP[m] = time.time() + (3600 if r.status_code in (429, 404) else 600)
            continue
        r.raise_for_status()
        parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        m_ = re.search(r"\{.*\}", text, re.S)
        if m_:
            try:
                return json.loads(m_.group(0)), m
            except json.JSONDecodeError:
                last = f"{m}: broken JSON"
                continue
    raise RuntimeError("Gemini video analysis failed: " + last)


def clean(d: dict, dur: float) -> dict:
    """Clamp, sort and sanity-check what the model returned (never trust times blindly)."""
    ev = []
    for e in d.get("events") or []:
        try:
            a, b = max(0.0, float(e.get("start", 0))), min(dur, float(e.get("end", 0)))
        except (TypeError, ValueError):
            continue
        if b - a < 0.8 or (NOT_MINE.search(str(e.get("label", ""))) and not e.get("kills")):
            continue                                          # too short, or the player died / spectated (not their play)
        kt = sorted(float(k) for k in (e.get("kill_times") or []) if isinstance(k, (int, float)) and a - 2 <= float(k) <= b + 2)
        ev.append({"start": a, "end": b, "kills": int(e.get("kills") or len(kt) or 0), "kill_times": kt,
                   "label": str(e.get("label", ""))[:80], "hype": max(1, min(10, int(e.get("hype") or 5)))})
    dead = []
    for x in d.get("dead") or []:
        try:
            a, b = max(0.0, float(x.get("start", 0))), min(dur, float(x.get("end", 0)))
        except (TypeError, ValueError):
            continue
        if b > a:
            dead.append({"start": a, "end": b, "what": str(x.get("what", ""))[:60]})
    return {"game": str(d.get("game", ""))[:40], "events": sorted(ev, key=lambda e: e["start"]),
            "dead": sorted(dead, key=lambda e: e["start"]), "summary": str(d.get("summary", ""))[:200]}


WINDOW_S, OVERLAP_S, FPS = 75.0, 8.0, 2.0


def windows(dur: float, size: float = WINDOW_S, overlap: float = OVERLAP_S) -> list[tuple[float, float]]:
    """Overlapping parts covering the whole video (a fight on a border is seen whole in one of them). Pure (tested)."""
    if dur <= size + 10:
        return [(0.0, dur)]
    out, a = [], 0.0
    while a < dur - 1:
        b = min(dur, a + size)
        out.append((a, b))
        if b >= dur:
            break
        a = b - overlap
    return out


WINDOW_NOTE = """
THIS REQUEST SHOWS ONLY THE PART FROM {a:.0f} s TO {b:.0f} s of the full video, at {fps:g} frames per second. Look at every frame
of this part. Report times in seconds of the FULL video (between {a:.0f} and {b:.0f})."""


def to_absolute(d: dict, a: float, b: float) -> dict:
    """The model may answer in seconds of the part (0..len) instead of the full video: detect that and shift. Pure (tested)."""
    times = [float(e.get(k, 0)) for e in d.get("events") or [] for k in ("start", "end") if isinstance(e.get(k), (int, float))]
    if a > 1 and times and max(times) <= (b - a) + 1 and min(times) < a - 1:
        sh = lambda x: x + a if isinstance(x, (int, float)) else x                       # noqa: E731
        for e in d.get("events") or []:
            e["start"], e["end"] = sh(e.get("start")), sh(e.get("end"))
            e["kill_times"] = [sh(k) for k in e.get("kill_times") or []]
        for x in d.get("dead") or []:
            x["start"], x["end"] = sh(x.get("start")), sh(x.get("end"))
    return d


def merge(parts: list[dict]) -> dict:
    """Events from overlapping parts -> one list: the same fight seen twice becomes one (kill times joined). Pure (tested)."""
    ev = sorted((e for p in parts for e in p["events"]), key=lambda e: e["start"])
    out: list[dict] = []
    for e in ev:
        if out and e["start"] <= out[-1]["end"] - 0.5:
            m = out[-1]
            m["end"] = max(m["end"], e["end"])
            kt = sorted(m["kill_times"] + e["kill_times"])
            m["kill_times"] = [k for i, k in enumerate(kt) if i == 0 or k - kt[i - 1] > 1.0]
            m["kills"] = max(m["kills"], e["kills"], len(m["kill_times"]))
            m["hype"] = max(m["hype"], e["hype"])
            if e["label"] and e["label"] not in m["label"] and len(m["label"]) < 60:
                m["label"] = f"{m['label']} / {e['label']}"
        else:
            out.append(dict(e, kill_times=list(e["kill_times"])))
    dead = sorted((x for p in parts for x in p["dead"]), key=lambda x: x["start"])
    first = next((p for p in parts if p.get("game")), {})
    return {"game": first.get("game", ""), "events": out, "dead": dead,
            "summary": " ".join(p.get("summary", "") for p in parts if p.get("summary"))[:300]}


def loud_gaps(src: Path, events: list[dict], dur: float, min_len: float = 2.0) -> list[tuple[float, float]]:
    """Stretches with gunfire-like sound bursts that NO window reported (the model can still miss a fight): asked again closely."""
    try:
        from .tools import highlights
        import numpy as np
        _, loud = highlights.signals(str(src))
    except Exception:
        return []
    if not len(loud):
        return []
    spikes = np.maximum(0, loud - np.convolve(loud, np.ones(9) / 9, mode="same"))
    thr = spikes.mean() + 2.5 * spikes.std()
    hot = [i * highlights.BIN for i, v in enumerate(spikes) if v > thr]
    gaps, cur = [], None
    for t in hot:
        if any(e["start"] - 2 <= t <= e["end"] + 2 for e in events):
            continue
        if cur and t - cur[1] <= 3:
            cur[1] = t
        else:
            if cur and cur[1] - cur[0] >= min_len:
                gaps.append(tuple(cur))
            cur = [t, t]
    if cur and cur[1] - cur[0] >= min_len:
        gaps.append(tuple(cur))
    return [(max(0.0, a - 6), min(dur, b + 4)) for a, b in gaps][:6]


def analyse(cfg: Config, src: Path, work: Path, dur: float, game: str = "", client: httpx.Client | None = None) -> dict | None:
    """Every action moment of the video (cached). None when no Gemini key is set up."""
    k = _key(cfg)
    if not k:
        return None
    cache = work.with_suffix(".events.json")
    stamp = f"{src.stat().st_size}-{int(src.stat().st_mtime)}"
    if cache.exists():
        try:
            c = json.loads(cache.read_text(encoding="utf-8"))
            if c.get("stamp") == stamp and c.get("events") is not None:
                return c
        except ValueError:
            pass
    key, models = k
    proxy = make_proxy(src, work.with_suffix(".proxy.mp4"))
    http = client or httpx.Client(timeout=120)
    f = upload(key, proxy, http)
    from concurrent.futures import ThreadPoolExecutor
    base = PROMPT.format(game=(game.strip() + " ") if game.strip() else "gaming ", dur=dur)
    used: list[str] = []

    failed: list[tuple[float, float]] = []

    def one(w: tuple[float, float], fps: float = FPS) -> dict | None:
        try:
            raw, m = ask_video(key, models, f, base + WINDOW_NOTE.format(a=w[0], b=w[1], fps=fps), http, window=w, fps=fps)
        except Exception:
            failed.append(w)                                  # Google busy for this part: keep the parts that worked
            return None
        used.append(m)
        return clean(to_absolute(raw, *w), dur)
    try:
        ws = windows(dur)
        jobs = [(w, FPS) for w in ws] + ([((0.0, dur), 1.0)] if len(ws) > 1 else [])   # + one look at the WHOLE video: the
        with ThreadPoolExecutor(min(7, len(jobs))) as ex:            # windows see details, the full pass sees every round in context
            parts = [p for p in ex.map(lambda j: one(*j), jobs) if p is not None]
        if not parts:
            raise RuntimeError("Gemini was busy for every part of the video (503/429); try again in a few minutes")
        info = merge(parts)
        if gaps := loud_gaps(src, info["events"], dur):              # gunfire nobody reported: look again, closer (4 fps)
            with ThreadPoolExecutor(min(6, len(gaps))) as ex:
                extra = [p for p in ex.map(lambda g: one(g, 4.0), gaps) if p is not None]
            info = merge([info, *extra])
    finally:
        try:
            http.delete(f"{API}/v1beta/{f['name']}", headers={"x-goog-api-key": key})    # do not leave the user's video on Google
        except httpx.HTTPError:
            pass
    out = info | {"stamp": stamp, "model": max(set(used), key=used.count) if used else "", "source": "gemini",
                  "windows": len(ws), "rechecked": len(gaps),
                  "missed": [w for w in failed if w[1] - w[0] < dur]}      # parts Gemini could not look at (busy): filled locally

    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


# ------------------------------------------------------------------ any vision model (OpenAI, Groq, OpenRouter, HF, local Ollama)
SHEET_PROMPT = """You are a professional {game}montage editor. The image is a grid of {n} video frames, ONE PER SECOND, in reading
order (left to right, top to bottom). The big number on each frame is its second in the video.
List the ACTION seconds of the recording player (first-person view): kills (kill banner/icon, killfeed entry, enemy drops), fights,
clutches, spike plant/defuse under fire. And the DEAD seconds: buy phase/menus, walking with no enemy, death cam/spectating,
round-end banners/scoreboard, loading. Use only the numbers printed on the frames.
Return ONLY JSON: {{"events": [{{"start": 0, "end": 0, "kills": 0, "kill_times": [], "label": "3-8 words", "hype": 1}}],
"dead": [{{"start": 0, "end": 0, "what": ""}}]}}"""
SHEET = 16          # seconds per sheet (4 x 4 tiles)


def frame_sheets(src: Path, work: Path, dur: float) -> list[tuple[Path, float, float]]:
    """One 4x4 sheet per 16 s, every tile stamped with its second (ffmpeg, one pass). Returns (sheet, start, end)."""
    import subprocess
    d = work.with_suffix(".sheets")
    d.mkdir(parents=True, exist_ok=True)
    for old in d.glob("s_*.jpg"):
        old.unlink()
    vf = ("fps=1,scale=320:180,drawtext=text='%{n}':x=8:y=6:fontsize=46:fontcolor=yellow:borderw=4:bordercolor=black,"
          "tile=4x4:padding=4:color=black")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vf", vf, "-q:v", "4", str(d / "s_%04d.jpg")],
                       capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        raise RuntimeError("frame sheets failed: " + r.stderr[-300:])
    out = []
    for i, p in enumerate(sorted(d.glob("s_*.jpg"))):
        a = i * SHEET
        out.append((p, float(a), float(min(dur, a + SHEET))))
    return out


def analyse_frames(cfg: Config, src: Path, work: Path, dur: float, game: str = "", llm=None, model: str = "") -> dict:
    """Video understanding with ANY vision-capable model: frame sheets -> events. The call goes through the Ollama client,
    which sends it to the connected cloud provider (OpenAI, Groq, OpenRouter, HF...) or to the local vision model."""
    import base64
    from concurrent.futures import ThreadPoolExecutor
    from .llm import Ollama
    cache = work.with_suffix(".events.json")
    stamp = f"{src.stat().st_size}-{int(src.stat().st_mtime)}"
    if cache.exists():
        try:
            c = json.loads(cache.read_text(encoding="utf-8"))
            if c.get("stamp") == stamp and c.get("events") is not None:
                return c
        except ValueError:
            pass
    llm = llm or Ollama(cfg)
    model = model or cfg.models.vision.name
    sheets = frame_sheets(src, work, dur)
    prompt = SHEET_PROMPT.format(game=(game.strip() + " ") if game.strip() else "gaming ", n=SHEET)

    def one(item):
        p, a, b = item
        try:
            msg = llm.message([{"role": "user", "content": prompt, "images": [base64.b64encode(p.read_bytes()).decode()]}],
                              model=model, json_mode=True)
            m = re.search(r"\{.*\}", msg.get("content", "") or "", re.S)
            d = json.loads(m.group(0)) if m else {}
        except Exception:
            return None
        part = clean(d, dur)                                  # numbers are absolute seconds (printed on the frames)
        part["events"] = [e for e in part["events"] if a - 2 <= e["start"] <= b + 2]
        part["dead"] = [x for x in part["dead"] if a - 2 <= x["start"] <= b + 2]
        return part
    with ThreadPoolExecutor(4) as ex:
        parts = [p for p in ex.map(one, sheets) if p is not None]
    if not parts:
        raise RuntimeError("the vision model could not read the frame sheets")
    from . import cloud
    used = cloud.shown(cfg, model)
    out = merge(parts) | {"stamp": stamp, "model": used, "source": "frames", "sheets": len(sheets), "read": len(parts)}
    cache.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def analyse_best(cfg: Config, src: Path, work: Path, dur: float, game: str = "") -> tuple[dict | None, str]:
    """The best video understanding available: the provider's native video (Gemini) -> frame sheets with the connected vision
    model (any provider) -> frame sheets with the local vision model. Returns (info, note)."""
    from . import providers
    p = providers.get(cfg)
    note = ""
    if p and p.can("video"):
        try:
            info = p.analyse_video(src, work, dur, game)
            if info and info.get("events"):
                return info, ""
        except Exception as e:
            note = f"{p.name} video analysis failed ({str(e)[:100]}); "
    try:
        return analyse_frames(cfg, src, work, dur, game), note + "frames read by " + cloud_or_local(cfg)
    except Exception as e:
        return None, note + f"frame analysis failed ({str(e)[:100]})"


def cloud_or_local(cfg: Config) -> str:
    from . import cloud
    return cloud.shown(cfg, cfg.models.vision.name)
