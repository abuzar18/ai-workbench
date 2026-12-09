"""Settings the overlay and the web page SHARE, so they can never disagree: which model/mode is selected, and where the
current conversation starts ("New chat"). One small JSON file, written atomically under a lock; both programs poll its mtime."""
from __future__ import annotations
import json
import time
from pathlib import Path
from .config import Config
from .locks import file_lock

MODES = ("auto", "chat", "fast", "main", "vision", "quality", "multi")
MULTI = ("fast", "main", "quality")


def _path(cfg: Config) -> Path:
    d = cfg.resolve(cfg.paths.memory)
    d.mkdir(parents=True, exist_ok=True)
    return d / "shared_prefs.json"


def load(cfg: Config) -> dict:
    try:
        d = json.loads(_path(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    mode = d.get("mode") if d.get("mode") in MODES else "auto"
    multi = [k for k in d.get("multi", ["main"]) if k in MULTI] or ["main"]
    return {"mode": mode, "multi": multi, "chat_since": float(d.get("chat_since") or 0), "session": str(d.get("session") or "main")}


def save(cfg: Config, mode: str | None = None, multi: list[str] | None = None, new_chat: bool = False,
         session: str | None = None) -> dict:
    p = _path(cfg)
    with file_lock(p.with_suffix(".lock"), timeout=5):
        d = load(cfg)
        if mode in MODES:
            d["mode"] = mode
        if multi is not None:
            d["multi"] = [k for k in multi if k in MULTI] or ["main"]
        if new_chat:
            d["chat_since"] = time.time()
        if session:
            d["session"] = session
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(p)
    return d


def mtime(cfg: Config) -> float:
    try:
        return _path(cfg).stat().st_mtime
    except OSError:
        return 0.0
