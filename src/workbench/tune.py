"""One-command speed tuning for Ollama on a small GPU: parallel requests, flash attention, 8-bit KV cache.

- OLLAMA_NUM_PARALLEL=N      tasks genuinely run at the same time (N = jobs.parallel)
- OLLAMA_FLASH_ATTENTION=1   faster attention and less VRAM
- OLLAMA_KV_CACHE_TYPE=q8_0  halves the memory the context needs, which is what makes 2 parallel slots fit in 8 GB
Sets them permanently (setx) and restarts Ollama so they take effect now."""
from __future__ import annotations
import os
import subprocess
import time
from pathlib import Path
from .config import Config


def settings(cfg: Config) -> dict[str, str]:
    return {"OLLAMA_NUM_PARALLEL": str(max(1, cfg.jobs.parallel)), "OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}


def ollama_app() -> Path | None:
    cands = [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama app.exe",
             Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/ollama.exe"]
    return next((c for c in cands if c.is_file()), None)


def apply(cfg: Config, run=subprocess.run, popen=subprocess.Popen, sleep=time.sleep, say=print) -> bool:
    if os.name != "nt":
        say("tune is for Windows. On Linux/macOS set these in the Ollama service environment:")
        for k, v in settings(cfg).items():
            say(f"  {k}={v}")
        return False
    env = dict(os.environ)
    for k, v in settings(cfg).items():
        run(["setx", k, v], capture_output=True, check=False)
        env[k] = v
        say(f"set {k}={v}")
    for exe in ("ollama app.exe", "ollama.exe"):
        run(["taskkill", "/F", "/IM", exe], capture_output=True, check=False)
    sleep(2)
    app = ollama_app()
    if not app:
        say("Settings saved. Start Ollama yourself (Start menu) so they apply.")
        return True
    popen([str(app)] if app.name == "ollama app.exe" else [str(app), "serve"], env=env, creationflags=0x00000008 | 0x00000200,
          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    say("Ollama restarted with the new settings. The first request after a restart loads the model (a few seconds).")
    return True
