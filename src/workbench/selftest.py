"""`wb selftest`: checks every real-world piece on THIS PC and prints PASS / FAIL / SKIP with the reason.
Paste the report (data/selftest.txt) to the developer and the exact broken part can be fixed."""
from __future__ import annotations
import os
import platform
import sys
import time
import traceback
from pathlib import Path

WIN = os.name == "nt"
CHECKS: list = []


def check(name: str, windows_only: bool = False):
    def deco(fn):
        CHECKS.append((name, windows_only, fn))
        return fn
    return deco


class Skip(Exception):
    pass


def _ctx(cfg):
    from .llm import Ollama
    from .tools import Ctx
    c = Ctx(cfg, Ollama(cfg))
    c.confirm = lambda d: "y"
    c.auto_approve = True
    return c


@check("system")
def _system(cfg):
    import importlib.util as u
    mods = ["faster_whisper", "sounddevice", "pyttsx3", "pywinauto", "mss", "pyautogui", "pyperclip", "playwright", "ddgs", "kokoro_onnx"]
    have = {m: bool(u.find_spec(m)) for m in mods}
    import workbench
    return f"code: {Path(workbench.__file__).parent} | {platform.platform()} python {platform.python_version()} | missing: {', '.join(m for m, ok in have.items() if not ok) or 'none'}"


@check("ollama + models")
def _ollama(cfg):
    from .llm import Ollama
    have = Ollama(cfg).installed()
    want = {cfg.models.main.name, cfg.models.vision.name, cfg.models.fast.name}
    miss = sorted(w for w in want if w not in have and w.split(":")[0] not in {h.split(":")[0] for h in have} )
    if miss:
        raise RuntimeError("models not installed: " + ", ".join(miss) + "  (run: ollama pull <name>)")
    return "reachable; models present: " + ", ".join(sorted(want))


@check("llm answers (fast model)")
def _llm(cfg):
    from .llm import Ollama
    t = time.time()
    r = Ollama(cfg).chat("Reply with exactly: OK", model=cfg.models.fast.name)
    if not r.strip():
        raise RuntimeError("empty reply")
    return f"{r.strip()[:40]!r} in {time.time() - t:.1f}s"


@check("microphone")
def _mic(cfg):
    import numpy as np
    import sounddevice as sd
    dev = sd.query_devices(kind="input")
    a = sd.rec(int(1.5 * 16000), samplerate=16000, channels=1, dtype="float32")
    sd.wait()
    lvl = float(np.sqrt(np.mean(a ** 2)))
    note = "very quiet: is the right mic selected?" if lvl < 0.0005 else "noisy room: raise voice.min_level" if lvl > cfg.voice.min_level else "ok"
    return f"{dev['name'][:40]} room level {lvl:.4f} (speech gate {cfg.voice.min_level}) - {note}"


@check("speech-to-text")
def _stt(cfg):
    import wave
    from . import voice
    import numpy as np
    t = time.time()
    voice._load(cfg)
    load = time.time() - t
    d = cfg.resolve(cfg.paths.workspace) / "_voice"
    d.mkdir(parents=True, exist_ok=True)
    f = d / "selftest_silence.wav"
    with wave.open(str(f), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes((np.random.randn(16000 * 3) * 150).astype("int16").tobytes())      # faint noise, no speech
    try:
        t = time.time()
        r = voice.transcribe_full(cfg, f)
    finally:
        f.unlink(missing_ok=True)
    if r["text"]:
        raise RuntimeError(f"hallucinated text from noise: {r['text']!r}  (raise voice.min_level / use wake_word)")
    return f"model {cfg.voice.stt_model} loaded in {load:.1f}s; noise correctly ignored ({time.time() - t:.1f}s)"


@check("speech output (you should HEAR 'self test')")
def _tts(cfg):
    from . import voice
    t = time.time()
    voice.speak(cfg, "Self test. If you can hear this, speech works.")
    log = cfg.root / "data" / "say.log"
    note = ""
    if log.exists() and log.stat().st_mtime > t - 5:
        note = " | fallback used: " + log.read_text(encoding="utf-8").splitlines()[-1][:160]
    return f"finished in {time.time() - t:.1f}s{note}"


@check("ffmpeg (video editing)")
def _ffmpeg(cfg):
    import shutil
    miss = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if miss:
        raise RuntimeError(f"{', '.join(miss)} not found on PATH (install: winget install Gyan.FFmpeg, then reopen the terminal)")
    return "ffmpeg + ffprobe found"


@check("web search")
def _web(cfg):
    from .tools import web
    out = web.web_search(_ctx(cfg), "python programming language")
    if "no results" in out.lower() and "http" not in out:
        raise RuntimeError(out[:150])
    return out.splitlines()[0][:100]


@check("screens + sharing permission", windows_only=True)
def _screens(cfg):
    from . import access
    rects = access.monitor_rects()
    return f"{len(rects)} screen(s); shared: {access.describe(cfg)}; control permission: {access.perm(cfg, 'control')}"


@check("typing into Notepad (focus + paste)", windows_only=True)
def _notepad_type(cfg):
    from .tools import screen
    ctx = _ctx(cfg)
    r = screen.open_app(ctx, "notepad")
    time.sleep(1.0)
    out = screen.type_in_window(ctx, "Notepad", "Hello from selftest")
    return f"{r} | {out}"


@check("background click + typing (your mouse must NOT move)", windows_only=True)
def _background(cfg):
    from .tools import background as bg, screen
    ctx = _ctx(cfg)
    ctx.llm.vision = lambda *a, **k: "(skipped vision)"
    hwnd, title = bg._find_hwnd(ctx, "Notepad")
    import ctypes
    from ctypes import wintypes as wt
    pt0 = wt.POINT(); ctypes.windll.user32.GetCursorPos(ctypes.byref(pt0))
    bg.win_look(ctx, "Notepad", "describe")
    s = ctx.winshot
    bg.win_click(ctx, "Notepad", s["w"] / 2, s["h"] / 2)
    bg.win_type(ctx, "Notepad", " BG-OK")
    time.sleep(0.4)
    pt1 = wt.POINT(); ctypes.windll.user32.GetCursorPos(ctypes.byref(pt1))
    moved = (pt0.x, pt0.y) != (pt1.x, pt1.y)
    el = screen._find("Notepad", "")
    try:
        text = el.get_value()
    except Exception:
        text = el.window_text()
    ok = "BG-OK" in (text or "")
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)          # close the Notepad window we used
    if not ok:
        raise RuntimeError(f"posted keys did not arrive in '{title}' (app ignores background input?). text={text[-40:]!r}")
    return f"typed in background ok; mouse {'MOVED (it should not have - maybe you moved it)' if moved else 'did not move'}. If Notepad asks to save, choose Don't save"


@check("Spotify opens", windows_only=True)
def _spotify(cfg):
    from .tools import screen
    try:
        return screen.open_app(_ctx(cfg), "spotify")
    except Exception as e:
        raise RuntimeError(f"{e}  (is Spotify installed?)")


@check("agent browser (Chrome + Playwright)")
def _browser(cfg):
    from .tools import browser
    p = browser.find_browser()
    import importlib.util as u
    if not u.find_spec("playwright"):
        raise RuntimeError("playwright is not installed")
    if not p:
        raise RuntimeError("Chrome/Edge not found")
    return f"browser: {p}"


@check("parallel speed (from earlier runs)")
def _parallel(cfg):
    from . import perf
    n = perf.observed_parallel(cfg)
    return f"observed parallel requests: {n} (run speed.bat to measure/tune)" if n else "no data yet: run speed.bat"


def run(cfg, only: str = "") -> list[tuple[str, str, str, float]]:
    rows = []
    for name, win_only, fn in CHECKS:
        if only and only.lower() not in name.lower():
            continue
        t = time.time()
        if win_only and not WIN:
            rows.append((name, "SKIP", "Windows only", 0.0))
            continue
        try:
            rows.append((name, "PASS", str(fn(cfg)), time.time() - t))
        except Skip as e:
            rows.append((name, "SKIP", str(e), time.time() - t))
        except Exception as e:
            tb = traceback.extract_tb(sys.exc_info()[2])[-1]
            rows.append((name, "FAIL", f"{type(e).__name__}: {e}  [{Path(tb.filename).name}:{tb.lineno}]", time.time() - t))
        print(f"{rows[-1][1]:5} {name}  ({rows[-1][3]:.1f}s)\n      {rows[-1][2]}", flush=True)
    return rows


def main(cfg, only: str = "") -> int:
    print("Workbench self test. Don't touch the mouse during the Notepad steps. You should hear a voice.\n")
    rows = run(cfg, only)
    f = sum(1 for r in rows if r[1] == "FAIL")
    report = "\n".join(f"{s:5} {n}: {d}" for n, s, d, _ in rows) + f"\n\n{len(rows) - f} ok / {f} failed"
    out = cfg.root / "data" / "selftest.txt"
    out.parent.mkdir(exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"\n{report}\n\nSaved to {out}. Send me this file/text.")
    return 1 if f else 0
