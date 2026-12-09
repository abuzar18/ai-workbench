"""Separate chat sessions (like ChatGPT's sidebar): a video chat and a cooking chat never mix. Every job carries the session it was
asked in; the follow-up history (jobs.recent_turns), the quick chat's memory and the web page's feed only show the CURRENT session.
The current session is shared by the web page and the floating mic (stored in shared_prefs.json via prefs.py).

data/memory/sessions.json: [{"id": "s-20261120-161500-ab12", "title": "Valorant montage", "created": ts, "last": ts}]
Jobs from before sessions existed belong to "main"."""
from __future__ import annotations
import json
import time
import uuid
from pathlib import Path
from .config import Config
from .locks import file_lock

MAIN = "main"


def _path(cfg: Config) -> Path:
    d = cfg.resolve(cfg.paths.memory)
    d.mkdir(parents=True, exist_ok=True)
    return d / "sessions.json"


def _load(cfg: Config) -> list[dict]:
    try:
        rows = json.loads(_path(cfg).read_text(encoding="utf-8"))
        return [r for r in rows if isinstance(r, dict) and r.get("id")]
    except (OSError, ValueError):
        return []


def _save(cfg: Config, rows: list[dict]) -> None:
    p = _path(cfg)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def list_sessions(cfg: Config) -> list[dict]:
    rows = _load(cfg)
    if not any(r["id"] == MAIN for r in rows):
        rows.append({"id": MAIN, "title": "Main chat", "created": 0, "last": 0})
    return sorted(rows, key=lambda r: -float(r.get("last") or 0))


def current(cfg: Config) -> str:
    from . import prefs
    sid = prefs.load(cfg).get("session") or MAIN
    return sid if any(r["id"] == sid for r in list_sessions(cfg)) else MAIN


def title_of(cfg: Config, sid: str) -> str:
    return next((r["title"] for r in list_sessions(cfg) if r["id"] == sid), "Main chat")


def new(cfg: Config, title: str = "") -> str:
    from . import prefs
    sid = time.strftime("s-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    with file_lock(_path(cfg).with_suffix(".lock"), timeout=5):
        rows = _load(cfg)
        rows.append({"id": sid, "title": title.strip()[:60], "created": time.time(), "last": time.time()})
        _save(cfg, rows)
    prefs.save(cfg, session=sid)
    return sid


def switch(cfg: Config, sid: str) -> str:
    from . import prefs
    if not any(r["id"] == sid for r in list_sessions(cfg)):
        raise ValueError(f"no chat '{sid}'")
    prefs.save(cfg, session=sid)
    return sid


def rename(cfg: Config, sid: str, title: str) -> None:
    with file_lock(_path(cfg).with_suffix(".lock"), timeout=5):
        rows = _load(cfg)
        hit = next((r for r in rows if r["id"] == sid), None)
        if hit is None:
            rows.append(hit := {"id": sid, "created": 0, "last": 0})
        hit["title"] = title.strip()[:60]
        _save(cfg, rows)


def delete(cfg: Config, sid: str) -> None:
    """Removes the chat from the list (its jobs and files stay on disk, they are just not shown). The current one moves to another."""
    from . import prefs
    with file_lock(_path(cfg).with_suffix(".lock"), timeout=5):
        _save(cfg, [r for r in _load(cfg) if r["id"] != sid])
    if current(cfg) == sid or prefs.load(cfg).get("session") == sid:
        rest = [r["id"] for r in list_sessions(cfg)]
        prefs.save(cfg, session=rest[0] if rest else MAIN)


def touch(cfg: Config, sid: str, task: str) -> None:
    """A message was sent in this chat: it moves to the top, and an untitled chat is named after its first message."""
    try:
        with file_lock(_path(cfg).with_suffix(".lock"), timeout=2):
            rows = _load(cfg)
            hit = next((r for r in rows if r["id"] == sid), None)
            if hit is None:
                rows.append(hit := {"id": sid, "title": "Main chat" if sid == MAIN else "", "created": time.time()})
            hit["last"] = time.time()
            if not hit.get("title"):
                words = " ".join(str(task).replace("[file:", " ").split())
                hit["title"] = (words[:42] + ("…" if len(words) > 42 else "")) or "New chat"
            _save(cfg, rows)
    except Exception:
        pass                                              # naming a chat must never block a task
