"""One-command setup of the optional extras: `wb setup [--gpu] [--kokoro] [--comfyui] [--video] [--all]`.

Every step is idempotent (safe to run again), resumable (downloads use .part files) and testable (network access goes through `fetch`,
commands through `run`). Heavy items are separate flags because they are big: ComfyUI + PyTorch is ~5 GB, the Kokoro voice ~350 MB.

Status bar: every command runs through `stream_run`, which pipes its output (the CLI hides child consoles, so pip/git output used to
vanish and a failure printed only "FAILED"), shows one live line (spinner, elapsed time, latest output line) and on failure prints
the last lines of output plus a plain-language reason."""
from __future__ import annotations
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from collections import deque
from pathlib import Path
from typing import Callable
from .config import Config

KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")
COMFY_REPO = "https://github.com/comfyanonymous/ComfyUI.git"
COMFY_ZIP = "https://codeload.github.com/comfyanonymous/ComfyUI/zip/refs/heads/master"
MANAGER_REPO = "https://github.com/ltdrdata/ComfyUI-Manager.git"
TORCH_INDEX = "https://download.pytorch.org/whl/cu121"
QUIET = lambda *a, **k: None  # noqa: E731


def fetch(url: str, dest: Path, say: Callable = print) -> Path:
    """Download with a progress line, resume-safe (writes dest.part then renames)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and dest.stat().st_size > 0:
        say(f"  already there: {dest.name}")
        return dest
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(req, timeout=60) as r:
        resumed = getattr(r, "status", 200) == 206
        total = int(r.headers.get("Content-Length", "0") or 0) + (have if resumed else 0)
        done = have if resumed else 0
        with part.open("ab" if resumed else "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
                done += len(chunk)
                if total:
                    say(f"\r  {dest.name}: {done / 1e6:.0f}/{total / 1e6:.0f} MB", end="")
    say("")
    part.replace(dest)
    return dest


# ------------------------------------------------------------------ running commands with a status line
class Ran:
    def __init__(self, returncode: int, tail: list[str]):
        self.returncode, self.tail = returncode, tail


HINTS = (("no space left", "the disk is full: free space on the data drive (PyTorch needs ~5 GB), then run setup again"),
         ("errno 28", "the disk is full: free space on the data drive, then run setup again"),
         ("could not resolve host", "no internet (or GitHub/PyPI is blocked): check the connection and run setup again"),
         ("getaddrinfo failed", "no internet (or GitHub/PyPI is blocked): check the connection and run setup again"),
         ("read timed out", "the download timed out: run setup again, it continues"),
         ("connection", "the download was cut off: run setup again, it continues"),
         ("no matching distribution", "no PyTorch build for this Python version: use 64-bit Python 3.10-3.12"),
         ("access is denied", "a file is in use: close ComfyUI (and anything using its folder), then run setup again"),
         ("winerror 5", "a file is in use: close ComfyUI, then run setup again"),
         ("permission denied", "a file is in use or read-only: close ComfyUI, then run setup again"),
         ("do not match the hashes", "a download was corrupted: run setup again"),
         ("not a git repository", "the ComfyUI folder is damaged: delete data\\comfyui and run setup again"))


def reason(tail: list[str]) -> str:
    text = "\n".join(tail).lower()
    for needle, why in HINTS:
        if needle in text:
            return why
    return "see the output lines above"


def stream_run(cmd: list[str], say: Callable = print, label: str = "", **kw) -> Ran:
    """Run a command with ONE live status line (spinner, elapsed time, latest output). Returns exit code + last 40 lines."""
    tail: deque[str] = deque(maxlen=40)
    last, t0, stop = [""], time.time(), threading.Event()
    name = label or os.path.basename(cmd[0])

    def tick() -> None:
        while not stop.wait(0.5):
            el = int(time.time() - t0)
            spin = "|/-\\"[int(time.time() * 2) % 4]
            say(f"\r  {spin} {name}  {el // 60}:{el % 60:02}  {last[0][:70]}".ljust(118)[:118], end="")
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             text=True, encoding="utf-8", errors="replace", **kw)
    except OSError as e:
        return Ran(127, [f"{cmd[0]}: {e}"])
    threading.Thread(target=tick, daemon=True).start()
    for line in p.stdout:                                   # type: ignore[union-attr]
        line = line.strip()
        if line:
            tail.append(line)
            last[0] = line
    p.wait()
    stop.set()
    el = int(time.time() - t0)
    say(f"\r  {'done' if p.returncode == 0 else 'FAILED'}: {name} ({el // 60}:{el % 60:02})".ljust(118))
    return Ran(p.returncode, list(tail))


def _ok(r, say: Callable, step: str) -> bool:
    """True when the command worked; otherwise prints WHY: the last output lines and a plain reason."""
    if r.returncode == 0:
        return True
    tail = list(getattr(r, "tail", None) or [])
    say(f"  !! {step} failed (exit code {r.returncode}). Last output:")
    for line in tail[-15:]:
        say("     " + line)
    say(f"  -> reason: {reason(tail)}")
    return False


def pip(args: list[str], run=stream_run, python: str | None = None, say: Callable = print, label: str = "pip install",
        resume: bool = False) -> bool:
    """resume=True: big downloads (PyTorch 2.5 GB) continue where a dropped connection left them (pip >= 25.1) instead of
    starting again from zero, which on a slow or flaky line meant it never finished."""
    extra = ["--retries", "10", "--timeout", "60"] + (["--resume-retries", "30"] if resume else [])
    r = run([python or sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--progress-bar", "off", *extra, *args],
            say=say, label=label)
    return _ok(r, say, label)


def _pip_can_resume(py: str, run=stream_run) -> bool:
    """pip learned --resume-retries in 25.1."""
    r = run([py, "-c", "import pip, sys; v = tuple(int(x) for x in pip.__version__.split('.')[:2]); sys.exit(0 if v >= (25, 1) else 1)"],
            say=QUIET, label="pip version")
    return r.returncode == 0


# ------------------------------------------------------------------ extras
def install_gpu_libs(cfg: Config, run=stream_run, say=print) -> bool:
    """CUDA 12 / cuDNN 9 libraries so speech-to-text can run on the GPU (about 1 GB)."""
    say("GPU speech libraries (nvidia-cublas-cu12, nvidia-cudnn-cu12)...")
    return pip(["nvidia-cublas-cu12", "nvidia-cudnn-cu12>=9,<10"], run, say=say, label="GPU speech libraries")


def install_video(cfg: Config, run=stream_run, say=print) -> bool:
    """yt-dlp (downloads from YouTube and ~1000 other sites) for the video tools. ffmpeg must be on PATH."""
    say("Video download tool (yt-dlp)...")
    ok = pip(["-U", "yt-dlp"], run, say=say, label="yt-dlp")
    if not shutil.which("ffmpeg"):
        say("  note: ffmpeg is not on PATH. Install it with:  winget install Gyan.FFmpeg   (then open a new window)")
    return ok


def install_kokoro(cfg: Config, run=stream_run, fetch_fn=fetch, say=print) -> bool:
    """Neural offline text-to-speech: the python package + 2 model files into data/models/."""
    say("Kokoro voice (kokoro-onnx + model files, ~350 MB)...")
    ok = pip(["kokoro-onnx"], run, say=say, label="kokoro-onnx")
    d = cfg.resolve("data/models")
    for f in KOKORO_FILES:
        fetch_fn(KOKORO_BASE + f, d / f, say)
    return ok and all((d / f).exists() for f in KOKORO_FILES)


def comfy_dir(cfg: Config) -> Path:
    return cfg.resolve(cfg.comfyui.path)


def _venv_py(root: Path) -> Path:
    return root / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install_comfyui(cfg: Config, run=stream_run, fetch_fn=fetch, say=print, which=shutil.which) -> bool:
    """ComfyUI (node-based image/video generation) in its own folder + its own virtual environment, so it can never break Workbench's libraries.
    Includes ComfyUI-Manager: models and extra nodes (Wan 2.1, LTX-Video, SDXL...) are then installed from inside ComfyUI with a click."""
    root = comfy_dir(cfg)
    say(f"ComfyUI into {root} (about 5 GB with PyTorch)...")
    have_code = (root / "main.py").exists()
    say("  step 1/5 ComfyUI code" + (" (already there)" if have_code else ""))
    if not have_code:
        if root.exists() and any(root.iterdir()):
            say(f"  !! {root} exists but has no main.py (an interrupted download?). Delete that folder and run setup again.")
            return False
        if which("git"):
            if not _ok(run(["git", "clone", "--depth", "1", "--progress", COMFY_REPO, str(root)], say=say, label="git clone ComfyUI"),
                       say, "git clone ComfyUI"):
                return False
        else:
            z = fetch_fn(COMFY_ZIP, root.parent / "comfyui.zip", say)
            with zipfile.ZipFile(z) as zf:
                top = zf.namelist()[0].split("/")[0]
                zf.extractall(root.parent)
            (root.parent / top).rename(root)
            z.unlink(missing_ok=True)
    nodes = root / "custom_nodes" / "ComfyUI-Manager"
    say("  step 2/5 ComfyUI-Manager" + (" (already there)" if nodes.exists() else ""))
    if not nodes.exists() and which("git"):
        _ok(run(["git", "clone", "--depth", "1", MANAGER_REPO, str(nodes)], say=say, label="git clone ComfyUI-Manager"), say,
            "ComfyUI-Manager (optional, continuing without it)")
    py = _venv_py(root)
    if py.exists() and run([str(py), "-c", "import sys"], say=QUIET, label="check venv").returncode != 0:
        say("  the ComfyUI Python environment is broken (moved, or Python was reinstalled): recreating it")
        shutil.rmtree(root / "venv", ignore_errors=True)
    say("  step 3/5 private Python environment" + (" (already there)" if py.exists() else ""))
    if not py.exists():
        if not _ok(run([sys.executable, "-m", "venv", str(root / "venv")], say=say, label="create venv"), say, "create venv"):
            return False
    has_torch = run([str(py), "-c", "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 3)"],
                    say=QUIET, label="check torch").returncode == 0
    say("  step 4/5 PyTorch with CUDA" + (" (already there)" if has_torch else
                                          " (~2.5 GB download: several minutes, the timer shows it is still working)"))
    if not has_torch:
        if not _pip_can_resume(str(py), run):                # old pip restarts a dropped 2.5 GB download from zero
            pip(["-U", "pip"], run, str(py), say=say, label="update pip (resumable downloads)")
        if not pip(["torch", "torchvision", "torchaudio", "--index-url", TORCH_INDEX], run, str(py), say=say,
                   label="PyTorch (CUDA)", resume=_pip_can_resume(str(py), run)):
            return False
    say("  step 5/5 ComfyUI requirements")
    if not pip(["-r", str(root / "requirements.txt")], run, str(py), say=say, label="ComfyUI requirements"):
        return False
    bat = cfg.root / "comfyui.bat"
    bat.write_text('@echo off\ncd /d "%~dp0' + str(root.relative_to(cfg.root) if root.is_relative_to(cfg.root) else root) + '"\n'
                   f'venv\\Scripts\\python.exe main.py --listen 127.0.0.1 --port {cfg.comfyui.port}\npause\n', encoding="utf-8")
    say("ComfyUI installed. Start it with comfyui.bat (or: wb comfyui). Models go in data\\comfyui\\models\\...; ComfyUI-Manager can fetch them.")
    return True


def comfy_running(cfg: Config) -> bool:
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{cfg.comfyui.port}/system_stats", timeout=2).status == 200
    except Exception:
        return False


def comfy_start(cfg: Config, popen=subprocess.Popen, say=print) -> bool:
    """Start ComfyUI in the background (hidden window) unless it already runs."""
    if comfy_running(cfg):
        return True
    root = comfy_dir(cfg)
    py = _venv_py(root)
    if not py.exists():
        say("ComfyUI is not installed. Run: python -m workbench.cli setup --comfyui")
        return False
    popen([str(py), "main.py", "--listen", "127.0.0.1", "--port", str(cfg.comfyui.port)], cwd=str(root),
          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
          creationflags=0x08000000 if os.name == "nt" else 0)
    for _ in range(60):
        if comfy_running(cfg):
            return True
        time.sleep(1)
    return False


def install_wan(cfg: Config, fetch_fn=fetch, say=print) -> bool:
    """Wan 2.2 TI2V 5B for REAL motion in story/cinematic shots (image-to-video in ComfyUI, 8 GB GPU). 18 GB, resumable."""
    from .videogen import WAN_FILES
    root = comfy_dir(cfg) / "models"
    if not (comfy_dir(cfg) / "main.py").exists():
        say("Wan 2.2 needs ComfyUI first: wb setup --comfyui")
        return False
    say("Wan 2.2 image-to-video models (10 GB + 6.7 GB + 1.4 GB, continue after a dropped connection):")
    for name, (sub, url) in WAN_FILES.items():
        dest = root / sub / name
        if dest.exists():
            say(f"  have {name}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        fetch_fn(url, dest, say=say)
    ok = all((root / sub / n).exists() for n, (sub, _) in WAN_FILES.items())
    say("  Wan 2.2 ready: story shots now get real motion" if ok else "  Wan 2.2 incomplete: run wb setup --wan again")
    return ok


def run_setup(cfg: Config, *, gpu=False, kokoro=False, comfyui=False, video=False, wan=False, say=print, **kw) -> dict[str, bool]:
    out = {}
    steps = [k for k, on in (("video", video), ("gpu", gpu), ("kokoro", kokoro), ("comfyui", comfyui), ("wan", wan)) if on]
    for i, k in enumerate(steps, 1):
        say(f"[{i}/{len(steps)}] ", end="")
        try:
            if k == "video":
                out[k] = install_video(cfg, say=say, **{a: v for a, v in kw.items() if a == "run"})
            elif k == "gpu":
                out[k] = install_gpu_libs(cfg, say=say, **{a: v for a, v in kw.items() if a == "run"})
            elif k == "kokoro":
                out[k] = install_kokoro(cfg, say=say, **{a: v for a, v in kw.items() if a in ("run", "fetch_fn")})
            elif k == "wan":
                out[k] = install_wan(cfg, say=say, **{a: v for a, v in kw.items() if a == "fetch_fn"})
            else:
                out[k] = install_comfyui(cfg, say=say, **kw)
        except Exception as e:                       # a crash in one extra must not hide the others or the reason
            say(f"  !! {k} crashed: {type(e).__name__}: {e}")
            out[k] = False
    say("Summary:")
    for k, v in out.items():
        say(f"  {'OK    ' if v else 'FAILED'} {k}")
    return out
