"""The assistant manages its own helper programs, so the user only ever talks to ONE app.

- Ollama (the language models): `ensure_ollama` starts it when it is not answering (with the speed settings from tune.py) and
  waits until it is ready. Called at app start and automatically by `llm.Ollama` when a call cannot connect, so a task never
  fails with "Ollama is not running" just because the Ollama app was closed.
- ComfyUI (image/video generation) is started on demand by `setup_tools.comfy_start`.
A file lock makes sure many tasks starting at once launch Ollama only once."""
from __future__ import annotations
import os
import shutil
import subprocess
import time
from pathlib import Path
import httpx
from .config import Config


def ollama_up(cfg: Config, timeout: float = 1.5) -> bool:
    try:
        return httpx.get(cfg.ollama.url.rstrip("/") + "/api/version", timeout=timeout).status_code == 200
    except Exception:
        return False


def ollama_exe() -> Path | None:
    from .tune import ollama_app
    app = ollama_app()
    if app:
        return app
    found = shutil.which("ollama")
    return Path(found) if found else None


def _launch(exe: Path, cfg: Config, popen=subprocess.Popen) -> None:
    from .tune import settings
    env = {**os.environ, **{k: os.environ.get(k, v) for k, v in settings(cfg).items()}}
    args = [str(exe)] if exe.name.lower() == "ollama app.exe" else [str(exe), "serve"]
    flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0      # DETACHED + new group: survives us, keeps its tray icon
    popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
          creationflags=flags, start_new_session=(os.name != "nt"))


def ensure_ollama(cfg: Config, wait: float = 40.0, popen=subprocess.Popen, up=None) -> bool:
    """True when Ollama answers (starting it if needed). Never raises."""
    up = up or ollama_up
    if up(cfg):
        return True
    from . import locks
    lock = cfg.resolve(cfg.paths.memory) / "ollama_start.lock"
    with locks.file_lock(lock, timeout=wait) as got:
        if up(cfg):
            return True                                   # another task started it while we waited
        exe = ollama_exe()
        if not exe:
            return False
        if got:
            try:
                _launch(exe, cfg, popen)
            except OSError:
                return False
        end = time.time() + wait
        while time.time() < end:
            if up(cfg):
                return True
            time.sleep(0.5)
    return up(cfg)


def ensure_ollama_background(cfg: Config) -> None:
    import threading
    threading.Thread(target=ensure_ollama, args=(cfg,), daemon=True).start()
