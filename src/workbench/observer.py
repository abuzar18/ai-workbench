"""'Learn from my screen': while you work on the screen you chose, look at it every N seconds, extract how YOU reply to people
(their message -> your reply) as TEXT, and delete the screenshot. The saved replies become examples the assistant imitates when it
writes for you (comments, DMs, emails), so it sounds like you and knows what you would answer.

Rules built in: only the screen you picked; only while no task is running (never steals the GPU from your jobs); nothing is
recorded if the active window looks private (incognito, password, bank...); unchanged screens are skipped; images are never kept.
Data: data/memory/observations.jsonl and replies.jsonl. `wb observe forget` deletes both."""
from __future__ import annotations
import json
import re
import threading
import time
from pathlib import Path
from . import access, jobs, locks
from .config import Config

PROMPT = ("You are reading a screenshot of the user's own computer to learn how the user communicates. "
          "If it shows a chat, comment thread, email or DM conversation, reply with ONLY a JSON object: "
          '{"app": "site or app", "partner": "who the user is talking to", "their_message": "the last message FROM the other person, verbatim", '
          '"user_reply": "the message the USER wrote in response, verbatim, or empty if none visible", "summary": "one short line"}. '
          "If it is not a conversation, reply with ONLY: NONE. If it shows passwords, banking, payment details or other private data, reply with ONLY: NONE.")
_state: dict = {"prev": None, "thread": None, "stop": threading.Event()}


def _file(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / "observe.json"


def load(cfg: Config) -> dict:
    out = {"on": False, "screen": 1}
    try:
        d = json.loads(_file(cfg).read_text(encoding="utf-8"))
        out["on"] = bool(d.get("on", False))
        out["screen"] = max(1, int(d.get("screen", 1)))
    except Exception:
        pass
    return out


def save(cfg: Config, on: bool | None = None, screen: int | None = None) -> dict:
    cur = load(cfg)
    if on is not None:
        cur["on"] = bool(on)
    if screen is not None:
        cur["screen"] = max(1, int(screen))
    _file(cfg).parent.mkdir(parents=True, exist_ok=True)
    _file(cfg).write_text(json.dumps(cur), encoding="utf-8")
    return load(cfg)


def _obs(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / "observations.jsonl"


def _replies(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / "replies.jsonl"


def forget(cfg: Config) -> None:
    for p in (_obs(cfg), _replies(cfg)):
        p.unlink(missing_ok=True)


def _append(p: Path, row: dict, keep: int = 600) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with locks.file_lock(p.with_suffix(".lock")):
        lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        lines.append(json.dumps(row, ensure_ascii=False))
        p.write_text("\n".join(lines[-keep:]) + "\n", encoding="utf-8")


def parse(reply: str) -> dict | None:
    """Model output -> row, or None when there is nothing worth keeping."""
    if not reply or reply.strip().upper().startswith("NONE"):
        return None
    m = re.search(r"\{.*\}", reply, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    row = {k: str(d.get(k, "")).strip()[:600] for k in ("app", "partner", "their_message", "user_reply", "summary")}
    return row if (row["user_reply"] or row["summary"]) else None


def record(cfg: Config, row: dict) -> None:
    row = dict(row, ts=int(time.time()))
    _append(_obs(cfg), row)
    if row["user_reply"] and row["their_message"]:
        prev = style_rows(cfg, 40)
        if not any(r["user_reply"] == row["user_reply"] for r in prev):          # same reply seen on consecutive looks
            _append(_replies(cfg), {k: row[k] for k in ("app", "partner", "their_message", "user_reply", "ts")})


def style_rows(cfg: Config, n: int = 8) -> list[dict]:
    p = _replies(cfg)
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def style_examples(cfg: Config, n: int = 8) -> str:
    """Block appended to the writing style guide: real examples of how the user replies."""
    rows = style_rows(cfg, n)
    if not rows:
        return ""
    ex = "\n".join(f'- They said: "{r["their_message"][:200]}"\n  You replied: "{r["user_reply"][:300]}"' for r in rows)
    return ("\n\nReal examples of how the user replies to people (learned from their screen). Match their length, tone, language and "
            "habits, and use them to judge what they would answer:\n" + ex)


def _grab(cfg: Config, monitor: int):
    import mss
    from PIL import Image
    with mss.mss() as sct:
        mons = sct.monitors[1:]
        if not 1 <= monitor <= len(mons):
            return None
        raw = sct.grab(mons[monitor - 1])
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    w = cfg.observe.max_width
    if img.width > w:
        img = img.resize((w, int(img.height * w / img.width)))
    return img


def _changed(img) -> bool:
    small = img.convert("L").resize((24, 14))
    cur = list(small.tobytes())
    prev = _state["prev"]
    _state["prev"] = cur
    return prev is None or sum(abs(a - b) for a, b in zip(cur, prev)) / len(cur) > 2.5


def tick(cfg: Config, llm=None, grab=_grab, title=None) -> str:
    """One look. Returns what happened (also used by tests)."""
    o = load(cfg)
    if not o["on"]:
        return "off"
    count = len(access.monitor_rects()) or 1
    if o["screen"] not in access.allowed(cfg, count):
        return "screen not shared"
    if jobs.active_count(cfg) > 0:
        return "busy"
    t = (title() if title else _title()).lower()
    if any(w in t for w in cfg.observe.skip_titles):
        return "private window"
    img = grab(cfg, o["screen"])
    if img is None:
        return "no screen"
    if not _changed(img):
        return "unchanged"
    d = cfg.resolve(cfg.paths.memory) / "_obs"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"o_{int(time.time() * 1000)}.png"
    try:
        img.save(path)
        if llm is None:
            from .llm import Ollama
            llm = Ollama(cfg)
        row = parse(llm.vision(PROMPT, [path]))
    finally:
        path.unlink(missing_ok=True)                 # the screenshot is never kept
    if row is None:
        return "nothing"
    record(cfg, row)
    return "saved"


def _title() -> str:
    try:
        from .tools.screen import _active_title
        return _active_title()
    except Exception:
        return ""


def _loop(cfg: Config) -> None:
    lock = cfg.resolve(cfg.paths.memory) / "observer.lock"
    if not locks.try_lock(lock):                      # another Workbench process already observes
        return
    while not _state["stop"].is_set():
        try:
            tick(cfg)
        except Exception:
            pass
        _state["stop"].wait(max(10, cfg.observe.interval_s))
    locks.unlock(lock)


def start(cfg: Config) -> None:
    if _state["thread"] and _state["thread"].is_alive():
        return
    _state["stop"].clear()
    t = threading.Thread(target=_loop, args=(cfg,), daemon=True)
    _state["thread"] = t
    t.start()
