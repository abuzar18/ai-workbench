"""Load test of the real job system: 7 tasks at once in 7 separate processes, parallel=6.
The stand-in assistant sleeps 1.0 s per task, so a queue would take ~7 s; real parallelism takes ~2 s (6 together, then the 7th)."""
import subprocess
import sys
import textwrap
import time
from workbench import jobs

RUNNER = textwrap.dedent('''
    import sys, time
    from workbench.config import load_config
    from workbench import jobs
    class A:
        def __init__(self, cfg): pass
        def ask(self, task, **kw):
            time.sleep(1.0)
            from types import SimpleNamespace as N
            return N(answer="done " + task, outputs=[], model="m", agent="writer", spoken="ok", id="r")
    cfg = load_config()
    jobs.run_job(cfg, sys.argv[1], assistant=A(cfg))
''')


def test_seven_tasks_run_side_by_side_not_in_a_queue(cfg, tmp_path, monkeypatch):
    cfg.jobs.parallel = 6
    (cfg.root / "config.yaml").write_text("jobs:\n  parallel: 6\n")
    monkeypatch.setenv("WB_CONFIG", str(cfg.root / "config.yaml"))
    ids = [jobs.submit(cfg, f"task {i}", spawn=False) for i in range(7)]
    script = tmp_path / "r.py"; script.write_text(RUNNER)
    t0 = time.time()
    ps = [subprocess.Popen([sys.executable, str(script), i], cwd=str(cfg.root)) for i in ids]
    for p in ps:
        assert p.wait(timeout=60) == 0
    wall = time.time() - t0
    rows = [jobs.read_job(cfg, i) for i in ids]
    assert all(r["status"] == "done" for r in rows)
    starts = sorted(r["started"] for r in rows)
    assert sum(1 for s in starts if s - starts[0] < 0.8) >= 6          # six began together
    assert wall < 5.0, f"looks like a queue: {wall:.1f}s for 7 x 1s tasks"
