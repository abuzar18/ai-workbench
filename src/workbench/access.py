"""Which screens the assistant may see and act on. Stored in data/memory/access.json and re-read on every action, so
changing it in the floating mic or the web UI applies immediately, even to a task that is already running.

screens: "all" | "none" | [1, 2, ...]  (monitor numbers as in Windows Display settings order / mss: 1 = primary)"""
from __future__ import annotations
import json
import os
import time
import uuid
from .config import Config
from . import locks

PERMS = {"control": True,        # move the mouse / type / press keys / open apps on your PC
         "browser": True,        # use the agent browser
         "custom_tools": True,   # run and build its own tools
         "confirm_send": False}  # ask you before sending/posting/submitting in the agent browser (off = fully trusted)
PERM_LABELS = {"control": "Control mouse & keyboard", "browser": "Use the agent browser",
               "custom_tools": "Build and run its own tools", "confirm_send": "Ask me before sending / posting"}


class AccessNeeded(PermissionError):
    """Raised by a tool that needs something you have not allowed yet. The tool runner turns it into an Allow/Deny prompt."""
    def __init__(self, msg: str, kind: str, detail: str = ""):
        super().__init__(msg)
        self.kind, self.detail = kind, detail


def _file(cfg: Config):
    return cfg.resolve(cfg.paths.memory) / "access.json"


_mon = {"t": 0.0, "v": []}


def monitor_rects() -> list[dict]:
    """Physical-pixel rectangles of each monitor (index 0 here = monitor 1). Empty list when it can't be read. Cached 5 s."""
    if time.time() - _mon["t"] < 5:
        return _mon["v"]
    _mon.update(t=time.time(), v=_monitor_rects())
    return _mon["v"]


def _monitor_rects() -> list[dict]:
    try:
        import mss
        with mss.mss() as sct:
            return [dict(m) for m in sct.monitors[1:]]
    except Exception:
        return []


def load(cfg: Config) -> dict:
    out = {"screens": "all", "camera": True, "perms": dict(PERMS)}
    try:
        d = json.loads(_file(cfg).read_text(encoding="utf-8"))
        s = d.get("screens", "all")
        if s in ("all", "none"):
            out["screens"] = s
        elif isinstance(s, list):
            out["screens"] = sorted({int(x) for x in s if int(x) > 0})
        out["camera"] = bool(d.get("camera", True))
        out["perms"] = {k: bool((d.get("perms") or {}).get(k, v)) for k, v in PERMS.items()}
    except Exception:
        pass
    return out


def save(cfg: Config, screens=None, camera: bool | None = None, perms: dict | None = None) -> dict:
    cur = load(cfg)
    if perms:
        cur["perms"].update({k: bool(v) for k, v in perms.items() if k in PERMS})
    if screens is not None:
        if screens not in ("all", "none"):
            screens = sorted({int(x) for x in screens if int(x) > 0}) or "none"
        cur["screens"] = screens
    if camera is not None:
        cur["camera"] = bool(camera)
    _file(cfg).parent.mkdir(parents=True, exist_ok=True)
    _file(cfg).write_text(json.dumps(cur), encoding="utf-8")
    return load(cfg)


def camera_allowed(cfg: Config) -> bool:
    return load(cfg)["camera"]


def allowed(cfg: Config, count: int) -> list[int]:
    """Monitor numbers (1..count) the assistant may use right now."""
    s = load(cfg)["screens"]
    if s == "all":
        return list(range(1, count + 1))
    if s == "none":
        return []
    return [n for n in s if 1 <= n <= count]


def describe(cfg: Config) -> str:
    s = load(cfg)["screens"]
    return "all screens" if s == "all" else "no screens" if s == "none" else "screen " + "+".join(map(str, s))


def perm(cfg: Config, name: str) -> bool:
    return load(cfg)["perms"].get(name, PERMS.get(name, True))


# ------------------------------------------------------------------ permission requests (Allow / Deny prompts)
# A task that needs something not yet allowed writes a request here and WAITS (up to `timeout` s). The floating mic and the
# web UI show it with buttons; answering applies the permission and the task carries on. Nothing is ever granted silently.
def _rq_file(cfg: Config):
    return cfg.resolve(cfg.paths.memory) / "requests.json"


def _rq_load(cfg: Config) -> list[dict]:
    try:
        return json.loads(_rq_file(cfg).read_text(encoding="utf-8"))
    except Exception:
        return []


def _rq_mutate(cfg: Config, fn):
    p = _rq_file(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    with locks.file_lock(p.with_suffix(".lock")):
        rows = [r for r in _rq_load(cfg) if time.time() - r["ts"] < 900]
        out = fn(rows)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rows), encoding="utf-8")
        tmp.replace(p)
    return out


def describe_request(r: dict) -> str:
    k, d = r["kind"], r.get("detail", "")
    who = f' for "{r["task"][:50]}"' if r.get("task") else ""
    if k == "screens":
        return ("see and use all your screens" if d in ("", "all") else f"see and use screen {d}") + who
    if k == "camera":
        return "use your camera" + who
    if k == "approve":
        return f"{d}" + who
    return PERM_LABELS.get(k, k).lower() + who


def ask(cfg: Config, kind: str, detail: str = "", tool: str = "", timeout: float | None = None, poll: float = 0.4, task: str = "") -> bool:
    """Create an Allow/Deny prompt and wait for the answer. False = denied or nobody answered in time."""
    timeout = float(timeout if timeout is not None else os.environ.get("WB_ASK_TIMEOUT", 120))
    jid = os.environ.get("WB_JOB_ID", "")
    if not task and jid:
        try:
            from . import jobs
            task = jobs.read_job(cfg, jid).get("task", "")
        except Exception:
            task = ""
    rid = uuid.uuid4().hex[:8]
    def add(rows: list) -> None:
        rows[:] = [r for r in rows if not (r["kind"] == kind and r.get("detail") == str(detail) and r["job_id"] == jid and r["status"] == "pending")]
        rows.append({"id": rid, "kind": kind, "detail": str(detail), "tool": tool, "job_id": jid, "task": task, "ts": time.time(), "status": "pending"})
    _rq_mutate(cfg, add)
    end = time.time() + timeout
    while time.time() < end:
        row = next((r for r in _rq_load(cfg) if r["id"] == rid), None)
        if row and row["status"] != "pending":
            _rq_mutate(cfg, lambda rows: rows.__setitem__(slice(None), [r for r in rows if r["id"] != rid]))
            return row["status"] == "allow"
        time.sleep(poll)
    _rq_mutate(cfg, lambda rows: rows.__setitem__(slice(None), [r for r in rows if r["id"] != rid]))
    return False


def _job_alive(cfg: Config, jid: str) -> bool:
    if not jid:
        return True
    try:
        from . import jobs
        return jobs.read_job(cfg, jid)["status"] in ("queued", "running")
    except Exception:
        return False


def pending(cfg: Config) -> list[dict]:
    """Open Allow/Deny prompts. A prompt whose task was stopped or died is dropped, never shown."""
    return [dict(r, text=describe_request(r)) for r in _rq_load(cfg)
            if r["status"] == "pending" and time.time() - r["ts"] < 600 and _job_alive(cfg, r.get("job_id", ""))]


def answer(cfg: Config, rid: str, decision: str) -> str:
    """decision: allow | always | deny. 'allow' for a screen/camera/permission request switches it ON; for an approval it is just this once."""
    row = next((r for r in _rq_load(cfg) if r["id"] == rid and r["status"] == "pending"), None)
    if row is None:
        return "gone"
    if decision in ("allow", "always"):
        k, d = row["kind"], row.get("detail", "")
        if k == "screens":
            cur = load(cfg)["screens"]
            if d in ("", "all"):
                save(cfg, "all")
            elif cur != "all":
                save(cfg, sorted((set() if cur == "none" else set(cur)) | {int(d)}))
        elif k == "camera":
            save(cfg, camera=True)
        elif k in PERMS:
            save(cfg, perms={k: True})
        elif k == "approve" and decision == "always":
            save(cfg, perms={"confirm_send": False})
    status = "allow" if decision in ("allow", "always") else "deny"
    _rq_mutate(cfg, lambda rows: [r.update(status=status) for r in rows if r["id"] == rid] and None)
    return status


def monitor_of(left: int, top: int, right: int, bottom: int) -> int:
    """1-based number of the monitor containing the centre of a rectangle (0 = unknown)."""
    cx, cy = (left + right) // 2, (top + bottom) // 2
    for i, r in enumerate(monitor_rects(), 1):
        if r["left"] <= cx < r["left"] + r["width"] and r["top"] <= cy < r["top"] + r["height"]:
            return i
    return 0
