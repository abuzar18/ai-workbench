"""Background jobs: run a task in a detached process so your terminal and mouse stay free.

data/jobs/<id>/job.json   status: queued -> running -> done | failed | stopped
data/jobs/<id>/steps.jsonl one line per tool call (live)
data/jobs/<id>/result.md   the final answer
Jobs run ONE AT A TIME (a lock file) because there is one 8 GB GPU; loading two models at once thrashes it.
"""
from __future__ import annotations
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path
from . import locks, runtime
from .config import Config

MODEL_KEYS = ("fast", "main", "vision", "quality")

LOCK_WAIT_S = 3600


def jobs_dir(cfg: Config) -> Path:
    d = cfg.resolve("data/jobs")
    d.mkdir(parents=True, exist_ok=True)
    return d


_JOB_ID = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")


def _job_dir(cfg: Config, job_id: str) -> Path:
    if not isinstance(job_id, str) or not _JOB_ID.match(job_id):
        raise ValueError("bad job id")
    return jobs_dir(cfg) / job_id


def _write(p: Path, data: dict) -> None:
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for i in range(8):
        try:
            os.replace(tmp, p)               # atomic: readers never see a half-written file
            return
        except PermissionError:              # Windows: a reader has the file open for a moment
            time.sleep(0.03 * (i + 1))
    os.replace(tmp, p)


def _read_json(p: Path) -> dict:
    last: Exception | None = None
    for i in range(8):
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (PermissionError, json.JSONDecodeError) as e:     # mid-replace on Windows / being written
            last = e
            time.sleep(0.03 * (i + 1))
    raise last  # type: ignore[misc]


def _mutate(cfg: Config, job_id: str, fn) -> dict:
    """Read-modify-write job.json under a per-job lock so the runner, the UI (stop), reaping and translation never
    overwrite each other's changes. fn(job) edits the dict in place."""
    d = _job_dir(cfg, job_id)
    with locks.file_lock(d / "job.lock"):
        job = _read_json(d / "job.json")
        fn(job)
        _write(d / "job.json", job)
    return job


def read_job(cfg: Config, job_id: str) -> dict:
    d = _job_dir(cfg, job_id)
    job = _read_json(d / "job.json")
    if job["status"] in ("queued", "running") and job.get("pid") and not alive(job["pid"]):
        def fail(j: dict) -> None:
            if j["status"] in ("queued", "running") and j.get("pid") and not alive(j["pid"]):     # re-check under the lock
                j["status"], j["error"], j["finished"] = "failed", "runner process died (crashed or was killed)", time.time()
        job = _mutate(cfg, job_id, fail)
    return job


def _update(cfg: Config, job_id: str, **kw) -> dict:
    return _mutate(cfg, job_id, lambda j: j.update(kw))


def _update_unless_stopped(cfg: Config, job_id: str, **kw) -> dict:
    """Used by the runner when it finishes: a Stop that arrived a moment earlier must not be overwritten by 'done'."""
    return _mutate(cfg, job_id, lambda j: None if j["status"] == "stopped" else j.update(kw))


def alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return code.value == 259                        # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def submit(cfg: Config, task: str, *, agent: str | None = None, model: str | None = None,
           slow: bool = False, speak: bool = False, spawn: bool = True,
           lang: str | None = None, via_voice: bool = False, context: str = "",
           models: list[str] | None = None, routed: bool = False, session: str | None = None) -> str:
    job_id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    from . import sessions
    session = session or sessions.current(cfg)
    sessions.touch(cfg, session, task)
    d = _job_dir(cfg, job_id)
    d.mkdir(parents=True)
    job = {"id": job_id, "task": task, "agent": agent, "model": model, "slow": slow, "speak": speak,
           "lang": lang, "via_voice": via_voice, "context": context, "models": models or [], "outputs": [], "spoken": "", "status": "queued", "created": time.time(), "pid": None, "error": "", "run_id": None, "routed": routed,
           "session": session}
    _write(d / "job.json", job)
    if spawn:
        env = dict(os.environ, WB_CONFIG=str(cfg.root / "config.yaml"), PYTHONUTF8="1", WB_JOB_ID=job_id)
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW      # hidden console that children inherit (DETACHED made every child open its own window)
        try:
            with open(d / "runner.log", "w", encoding="utf-8") as log:      # the child keeps its own copy; the parent must not hold it open (leak + Windows can't delete the folder)
                p = subprocess.Popen(runtime.spawn_cmd("--job", job_id), cwd=str(cfg.root), env=env,
                                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=flags,
                                     start_new_session=(os.name != "nt"))
        except Exception as e:                       # no runner = nobody would ever move it out of 'queued'
            _update(cfg, job_id, status="failed", error=f"could not start the runner: {type(e).__name__}: {e}", finished=time.time())
            return job_id
        _update(cfg, job_id, pid=p.pid)
    return job_id


def _recent_live(cfg: Config, days: float) -> list[dict]:
    """Queued/running jobs created in the last `days`, however many finished jobs (quick replies) came after them.
    Job ids start with the creation time, so the folder name alone skips old jobs without reading them."""
    cutoff = time.strftime("%Y%m%d-%H%M%S", time.localtime(time.time() - days * 86400))
    out = []
    for d in sorted(jobs_dir(cfg).iterdir(), reverse=True):
        if d.name < cutoff:
            break
        if not _JOB_ID.match(d.name) or not (d / "job.json").exists():
            continue
        try:
            j = _read_json(d / "job.json")
            if j.get("status") in ("queued", "running"):
                out.append(read_job(cfg, d.name))          # read_job marks a dead runner as failed
        except Exception:
            continue
    return out


def list_jobs(cfg: Config, n: int = 30) -> list[dict]:
    out = []
    for d in sorted(jobs_dir(cfg).iterdir(), reverse=True):
        if (d / "job.json").exists():
            try:
                out.append(read_job(cfg, d.name))
            except Exception:
                continue
        if len(out) >= n:
            break
    return out


def steps(cfg: Config, job_id: str, last: int = 40) -> list[dict]:
    p = _job_dir(cfg, job_id) / "steps.jsonl"
    if not p.exists():
        return []
    rows = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:                 # the runner is mid-write on the last line
            continue
    return rows[-last:]


def result(cfg: Config, job_id: str) -> str:
    p = _job_dir(cfg, job_id) / "result.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def stop(cfg: Config, job_id: str) -> str:
    job = read_job(cfg, job_id)
    if job["status"] not in ("queued", "running"):
        return f"job is already {job['status']}"
    pid = job.get("pid")
    if pid and alive(pid):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            os.killpg(pid, signal.SIGTERM) if hasattr(os, "killpg") else os.kill(pid, signal.SIGTERM)
    _update(cfg, job_id, status="stopped", error="stopped by you")
    release_lock(cfg, only_if_pid=pid)
    release_desktop(cfg, pid)
    return "stopped"


def stop_all(cfg: Config) -> int:
    """The big red button: stop every queued/running task right now."""
    n = 0
    for j in list_jobs(cfg, 50):
        if j.get("status") in ("queued", "running"):
            try:
                stop(cfg, j["id"])
                n += 1
            except Exception:
                pass
    return n


def desktop_busy(cfg: Config) -> bool:
    """True while some task is driving the mouse/keyboard (used by the screen badges)."""
    path = _desktop_path(cfg)
    if locks.holds(path):
        return True
    if locks.try_lock(path):
        locks.unlock(path)
        return False
    return True


# ------------------------------------------------------------------ run slots + desktop lock
# `parallel` slots let that many tasks run side by side. Chat/research/writing tasks overlap freely; only one task at a
# time may drive the mouse and keyboard (the desktop lock), so two screen tasks never fight over the cursor.
# These are OS-level locks (see locks.py): released automatically if the runner crashes or is killed.
def _lock(cfg: Config, i: int = 0) -> Path:
    return jobs_dir(cfg) / ("gpu.lock" if i == 0 else f"gpu{i}.lock")


def acquire_lock(cfg: Config, timeout: float = LOCK_WAIT_S, poll: float = 0.2) -> bool:
    end = time.time() + timeout
    while True:
        for i in range(_slots(cfg)):
            if locks.try_lock(_lock(cfg, i)):
                return True
        if time.time() >= end:
            return False
        time.sleep(poll)


def release_lock(cfg: Config, only_if_pid: int | None = None) -> None:
    """Releases the slot(s) THIS process holds. (A killed runner's slot is freed by the OS, nothing to do for other pids.)"""
    if only_if_pid is not None and only_if_pid != os.getpid():
        return
    for i in range(max(_slots(cfg), cfg.jobs.parallel) + 2):
        locks.unlock(_lock(cfg, i))


def active_count(cfg: Config) -> int:
    return sum(1 for j in _recent_live(cfg, 2) if j.get("status") == "running")


def free_slot(cfg: Config) -> bool:
    return active_count(cfg) < _slots(cfg)


def _slots(cfg: Config) -> int:
    from .cloud import slots
    return slots(cfg, "jobs")


def _desktop_path(cfg: Config) -> Path:
    return jobs_dir(cfg) / "desktop.lock"


def acquire_desktop(cfg: Config, timeout: float = 600, poll: float = 0.5) -> bool:
    end = time.time() + timeout
    while True:
        if locks.try_lock(_desktop_path(cfg), reentrant=True):
            return True
        if time.time() >= end:
            return False
        time.sleep(poll)


def release_desktop(cfg: Config, pid: int | None = None) -> None:
    if pid is None or pid == os.getpid():
        locks.unlock(_desktop_path(cfg))


# -------------------------------------------------------------------------- runner
def run_job(cfg: Config, job_id: str, assistant=None) -> dict:
    """Executed inside the detached process (or directly in tests)."""
    from .assistant import Assistant
    d = _job_dir(cfg, job_id)
    job = read_job(cfg, job_id)
    if job["status"] == "stopped":
        return job
    if not acquire_lock(cfg):
        return _update(cfg, job_id, status="failed", error="timed out waiting for the GPU queue")
    try:
        job = read_job(cfg, job_id)
        if job["status"] == "stopped":                   # you stopped it while it waited in the queue
            return job
        _update(cfg, job_id, status="running", started=time.time(), pid=os.getpid())
        a = assistant or Assistant(cfg)
        log = (d / "steps.jsonl").open("a", encoding="utf-8")

        def on_step(s: dict) -> None:
            log.write(json.dumps({"t": time.time(), **s}, ensure_ascii=False, default=str) + "\n")
            log.flush()

        keys = [k for k in (job.get("models") or []) if k in MODEL_KEYS] or [job.get("model")]
        earlier = recent_context(cfg, exclude=job_id)
        ctxt = (job.get("context") or "") + (f"\n[Earlier in this conversation:\n{earlier}\nIf the new message is a short follow-up ('view my screen', 'try again', 'yes', 'do it'), the real request is the earlier one that was not answered properly: fulfil that now.]" if earlier else "")
        common = dict(agent=job.get("agent"), on_step=on_step, lang=job.get("lang"),
                      via_voice=bool(job.get("via_voice")), context=ctxt, route_llm=not job.get("routed"))
        r = a.ask(job["task"], model_key=keys[0], allow_slow=True if job.get("slow") else None, **common)
        if len(keys) > 1:
            parts, outputs = [f"## {r.model}\n{r.answer}"], list(r.outputs)
            if r.agent == "computer_operator":           # never repeat actions on the PC with a second model
                parts.append("(PC-control tasks run once, with the first model, so nothing is done twice.)")
            else:
                for k in keys[1:]:
                    if read_job(cfg, job_id)["status"] == "stopped":
                        break
                    r2 = a.ask(job["task"], model_key=k, **common)
                    parts.append(f"## {r2.model}\n{r2.answer}")
                    outputs += r2.outputs
            r.answer = "\n\n".join(parts)
            r.outputs = list(dict.fromkeys(outputs))
            r.model = "multi: " + ", ".join(keys)
        log.close()
        r.answer = (r.answer or "") + tool_facts(steps(cfg, job_id, last=200))
        (d / "result.md").write_text(r.answer, encoding="utf-8")
        job = _update_unless_stopped(cfg, job_id, status="done", finished=time.time(), run_id=r.id, used_agent=r.agent,
                                     used_model=_shown(cfg, r.model), outputs=r.outputs, spoken=r.spoken)
        try:
            from .translate import to_english
            tr = to_english(cfg, job["task"], r.answer, job.get("lang")) if cfg.translate_english else {}
            if tr:
                job = _update(cfg, job_id, **tr)
        except Exception:
            pass
        if job.get("speak"):
            try:
                from .voice import speak
                speak(cfg, r.spoken or "Task finished.")
            except Exception:
                pass
        if STUCK.search(r.answer or ""):
            _learn(cfg, job)
        return job
    except Exception as e:
        failed = _update_unless_stopped(cfg, job_id, status="failed", error=f"{type(e).__name__}: {e}", finished=time.time())
        _learn(cfg, failed)
        return failed
    finally:
        release_desktop(cfg, os.getpid())
        release_lock(cfg, only_if_pid=os.getpid())


def tool_facts(rows: list[dict]) -> str:
    """What the tools REALLY did (their own 'wrote ...' lines), appended under the answer. Small models sometimes describe other
    seconds or files than they made; this footer is copied from the tool results, so the user always sees the truth."""
    made = []
    for s in rows:
        res = str(s.get("result", ""))
        if res.startswith(("wrote ", "downloaded ", "saved ")):
            made.append(res.split("\n")[0][:260])
        elif res.startswith("ran ") and "\nnew files: " in res:          # run_python: its own scripts make real files too
            files = [f for f in res.rsplit("\nnew files: ", 1)[1].split("\n")[0].split(", ") if f.startswith("exports/")]
            made += [f"wrote {f} (own script {res.split(':')[0][4:]})" for f in files]
    if not made:
        return ""
    return "\n\n---\n**Done by the tools:**\n" + "\n".join(f"- {m}" for m in dict.fromkeys(made))


STUCK = re.compile(r"I got stuck repeating|I stopped because|could not|couldn't|was not able|wasn't able|nahi ho (?:saka|paya)", re.I)


def _learn(cfg: Config, job: dict) -> None:
    """A short PC command that failed or got stuck: design a skill for it now, so next time it runs instantly (skillbook)."""
    try:
        from . import skillbook
        skillbook.learn_from_failure(cfg, job.get("task", ""))
    except Exception:
        pass


def busy(cfg: Config) -> bool:
    """True when every run slot is taken, so a quick reply would have to wait behind a running task."""
    return not free_slot(cfg)


def recent_turns(cfg: Config, exclude: str = "", n: int = 6, max_age_s: int = 6 * 3600, since: float = 0.0,
                 task_chars: int = 400, ans_chars: int = 700, session: str | None = None) -> list[tuple[str, str]]:
    """The last finished exchanges (user text, answer), oldest first, from the job store both the overlay and the web page write to.
    Only the CURRENT chat session (a video chat never leaks into a cooking chat). `since` = "New chat" in older versions."""
    from . import sessions
    sid = session or sessions.current(cfg)
    rows, now = [], time.time()
    for j in list_jobs(cfg, 60):
        c = j.get("created", 0)
        if j["id"] == exclude or j.get("status") not in ("done", "failed", "stopped") or now - c > max_age_s or c <= since:
            continue
        if (j.get("session") or sessions.MAIN) != sid:
            continue
        try:
            ans = (_job_dir(cfg, j["id"]) / "result.md").read_text(encoding="utf-8")
        except OSError:
            ans = j.get("error") or j.get("status", "")
        rows.append((c, j["task"][:task_chars], " ".join(ans.split())[:ans_chars]))
    return [(t, a) for _, t, a in sorted(rows)[-n:]]       # job ids only have 1-second resolution: order by creation time


def recent_context(cfg: Config, exclude: str = "", n: int = 4, max_age_s: int = 6 * 3600, chars: int = 1000) -> str:
    """The same turns as text, so a follow-up ('did you type?', 'do that again') has something to refer to."""
    from . import prefs
    rows = recent_turns(cfg, exclude, n, max_age_s, since=prefs.load(cfg)["chat_since"], task_chars=200, ans_chars=260)
    return "\n".join(f"User: {t}\nAssistant: {a}" for t, a in rows)[-chars:]


def _shown(cfg: Config, model: str) -> str:
    from .cloud import shown
    return shown(cfg, model)


def submit_done(cfg: Config, task: str, reply: str, *, lang: str | None = None, via_voice: bool = False,
                model: str = "", spoken: str = "") -> str:
    """Record an instantly answered request as a finished job so it shows up in the feed like any other."""
    jid = submit(cfg, task, spawn=False, lang=lang, via_voice=via_voice)
    d = _job_dir(cfg, jid)
    (d / "result.md").write_text(reply, encoding="utf-8")
    _update(cfg, jid, status="done", started=time.time(), finished=time.time(), used_agent="quick-reply",
            used_model=_shown(cfg, model), spoken=spoken or reply)
    return jid


def prune(cfg: Config, days: int = 30) -> int:
    """Delete finished job folders older than `days`, plus stale voice scratch files. Returns how many jobs were removed."""
    import shutil
    cutoff, n = time.time() - days * 86400, 0
    for d in jobs_dir(cfg).iterdir():
        try:
            j = read_job(cfg, d.name)
        except Exception:
            continue
        if j.get("status") in ("done", "failed", "stopped") and (j.get("finished") or j.get("created") or 0) < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            n += not d.exists()                          # only count folders really removed (a file still open on Windows blocks it)
    vd = cfg.resolve(cfg.paths.workspace) / "_voice"
    if vd.is_dir():
        for f in vd.glob("*"):
            if f.stat().st_mtime < time.time() - 3600:
                f.unlink(missing_ok=True)
    return n


def reap(cfg: Config) -> int:
    """Mark 'running' jobs whose runner process died (crash, killed, reboot) as failed, so nothing waits forever."""
    n = 0
    for j in _recent_live(cfg, 30):
        if j.get("status") == "running" and j.get("pid") and not alive(int(j["pid"])):
            _update(cfg, j["id"], status="failed", finished=time.time(), error="the background runner stopped unexpectedly")
            n += 1
    return n


def translate_quick(cfg: Config, jid: str, task: str, reply: str, lang: str | None) -> None:
    """Add English translations to an already-finished (quick-reply) job, in the background."""
    import threading

    def run():
        from .translate import to_english
        tr = to_english(cfg, task, reply, lang)
        if tr:
            _update(cfg, jid, **tr)
    threading.Thread(target=run, daemon=True).start()


def translate_job(cfg: Config, jid: str) -> dict:
    """On-demand English translation of one finished job (the EN button)."""
    from .translate import to_english
    j = read_job(cfg, jid)
    tr = to_english(cfg, j["task"], result(cfg, jid), j.get("lang"))
    return _update(cfg, jid, **tr) if tr else j
