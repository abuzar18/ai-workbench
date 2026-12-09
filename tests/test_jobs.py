import json
import os
import sys
import time
from workbench import jobs
from workbench.assistant import Assistant
from tests.conftest import FakeLLM


def test_submit_and_run_job_in_process(cfg):
    jid = jobs.submit(cfg, "hello there", spawn=False)
    assert jobs.read_job(cfg, jid)["status"] == "queued"
    call = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "list_files", "arguments": {}}}]}
    a = Assistant(cfg, FakeLLM([call, "all done"]))
    job = jobs.run_job(cfg, jid, assistant=a)
    assert job["status"] == "done" and job["used_agent"] == "generalist"
    assert jobs.result(cfg, jid) == "all done"
    assert jobs.steps(cfg, jid)[0]["tool"] == "list_files"
    assert jobs.acquire_lock(cfg, timeout=0.2) and not jobs.locks.holds(jobs._lock(cfg, 1))   # slot was released
    jobs.release_lock(cfg)


def test_failed_job_records_error_and_releases_lock(cfg):
    jid = jobs.submit(cfg, "x", spawn=False)
    class Boom(Assistant):
        def ask(self, *a, **k): raise RuntimeError("model exploded")
    job = jobs.run_job(cfg, jid, assistant=Boom(cfg, FakeLLM()))
    assert job["status"] == "failed" and "model exploded" in job["error"]
    assert jobs.acquire_lock(cfg, timeout=0.2)                # slot was released
    jobs.release_lock(cfg)


HOLDER = ("import sys,time\nfrom pathlib import Path\nfrom workbench import locks\n"
          "ok=[locks.try_lock(Path(x)) for x in sys.argv[1:]]\nprint('ok' if all(ok) else 'fail', flush=True)\ntime.sleep(60)\n")


def _holder(*paths):
    """A separate process that holds OS locks on the given files until killed."""
    import subprocess
    p = subprocess.Popen([sys.executable, "-c", HOLDER, *map(str, paths)], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "ok"
    return p


def test_queue_lock_blocks_then_recovers_from_dead_holder(cfg):
    cfg.jobs.parallel = 1
    assert jobs.acquire_lock(cfg, timeout=1)
    jobs.release_lock(cfg)
    h = _holder(jobs._lock(cfg, 0))
    try:
        assert not jobs.acquire_lock(cfg, timeout=0.5, poll=0.1)   # held by another live process
        h.kill(); h.wait()
        assert jobs.acquire_lock(cfg, timeout=2, poll=0.1)         # the OS freed it: no stale-file cleanup needed
        jobs.release_lock(cfg)
    finally:
        h.kill()


def test_stop_before_start_prevents_run(cfg):
    jid = jobs.submit(cfg, "x", spawn=False)
    assert jobs.stop(cfg, jid) == "stopped"
    job = jobs.run_job(cfg, jid, assistant=Assistant(cfg, FakeLLM()))
    assert job["status"] == "stopped"


def test_dead_runner_is_reported_as_failed(cfg):
    jid = jobs.submit(cfg, "x", spawn=False)
    jobs._update(cfg, jid, status="running", pid=99999999)
    assert jobs.read_job(cfg, jid)["status"] == "failed"


def test_real_detached_process_end_to_end(cfg, tmp_path, monkeypatch):
    """Spawns the actual runner process with a stub 'ollama' so nothing needs a GPU."""
    stub = tmp_path / "stubllm.py"
    stub.write_text("import workbench.llm as L\n"
                    "L.Ollama.installed=lambda s:{'qwen3:8b'}\n"
                    "L.Ollama.message=lambda s,m,model,tools=None,think=False,json_mode=False:{'role':'assistant','content':'bg-ok'}\n"
                    "from workbench.config import load_config\nfrom workbench.jobs import run_job\nimport sys\n"
                    "run_job(load_config(), sys.argv[1])\n")
    (cfg.root / "config.yaml").write_text("{}\n")
    jid = jobs.submit(cfg, "say something", spawn=False)
    import subprocess
    p = subprocess.Popen([sys.executable, str(stub), jid], cwd=cfg.root, env=dict(os.environ, WB_CONFIG=str(cfg.root / "config.yaml")))
    assert p.wait(timeout=60) == 0
    assert jobs.read_job(cfg, jid)["status"] == "done" and jobs.result(cfg, jid) == "bg-ok"


def test_two_slots_run_side_by_side_and_third_waits(cfg):
    cfg.jobs.parallel = 2
    jobs.jobs_dir(cfg).mkdir(parents=True, exist_ok=True)
    h = [_holder(jobs._lock(cfg, 0)), _holder(jobs._lock(cfg, 1))]
    try:
        assert not jobs.acquire_lock(cfg, timeout=0.4, poll=0.1)     # both slots taken: wait
        h[1].kill(); h[1].wait()
        assert jobs.acquire_lock(cfg, timeout=2, poll=0.1)           # a dead holder frees its slot
        jobs.release_lock(cfg)
    finally:
        for p in h:
            p.kill()


def test_desktop_lock_is_exclusive_between_processes(cfg):
    jobs.jobs_dir(cfg).mkdir(parents=True, exist_ok=True)
    h = _holder(jobs._desktop_path(cfg))
    try:
        assert not jobs.acquire_desktop(cfg, timeout=0.3, poll=0.1)
        h.kill(); h.wait()
        assert jobs.acquire_desktop(cfg, timeout=2, poll=0.1) and jobs.acquire_desktop(cfg, timeout=1)   # re-entrant
        jobs.release_desktop(cfg)
        assert not jobs.locks.holds(jobs._desktop_path(cfg))
    finally:
        h.kill()


def test_concurrent_job_updates_do_not_lose_writes(cfg):
    import threading
    jid = jobs.submit(cfg, "x", spawn=False)
    def bump(k):
        for i in range(25):
            jobs._mutate(cfg, jid, lambda j: j.__setitem__(k, j.get(k, 0) + 1))
    ts = [threading.Thread(target=bump, args=(k,)) for k in "abcd"]
    [t.start() for t in ts]; [t.join() for t in ts]
    j = jobs.read_job(cfg, jid)
    assert all(j[k] == 25 for k in "abcd")


def test_job_id_is_validated(cfg):
    import pytest
    for bad in ("../../etc", "x", "20250101-000000-zzzz/.."):
        with pytest.raises(ValueError):
            jobs._job_dir(cfg, bad)


def test_runner_finish_does_not_overwrite_stop(cfg):
    jid = jobs.submit(cfg, "x", spawn=False)
    jobs._update(cfg, jid, status="stopped")
    jobs._update_unless_stopped(cfg, jid, status="done")
    assert jobs.read_job(cfg, jid)["status"] == "stopped"


def test_agent_store_rejects_traversal_and_survives_bad_yaml(cfg):
    import pytest
    from workbench.agents.spec import AgentStore
    st = AgentStore(cfg)
    for bad in ("../../x", "a/b", ""):
        with pytest.raises(KeyError):
            st.approve(bad)
        with pytest.raises(KeyError):
            st.reject(bad)
    (st.active / "broken.yaml").write_text("{{{ not yaml")
    assert isinstance(st.list_active(), list)                       # one bad file doesn't break routing


def test_running_job_still_counted_after_many_quick_replies(cfg):
    jid = jobs.submit(cfg, "long task", spawn=False)
    jobs._update(cfg, jid, status="running", pid=os.getpid())
    time.sleep(1.1)                                   # job ids carry seconds: quick replies must sort after it
    for i in range(20):
        jobs.submit_done(cfg, f"hi {i}", "hello")
    assert jobs.active_count(cfg) == 1 and jobs.busy(cfg) is (cfg.jobs.parallel <= 1)


def test_runner_that_cannot_start_marks_job_failed(cfg, monkeypatch):
    def boom(*a, **k):
        raise FileNotFoundError("no python")
    monkeypatch.setattr(jobs.subprocess, "Popen", boom)
    jid = jobs.submit(cfg, "task")
    j = jobs.read_job(cfg, jid)
    assert j["status"] == "failed" and "could not start the runner" in j["error"]


def test_looking_at_the_screen_does_not_take_the_desktop_lock():
    from workbench.tools.base import SCREEN_TOOLS, LOOK_TOOLS
    assert not SCREEN_TOOLS & LOOK_TOOLS and {"click", "type_text", "ui_click"} <= SCREEN_TOOLS
