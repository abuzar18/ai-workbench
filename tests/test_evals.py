"""Self-evaluation checks engine (the real tasks run on the PC with `wb eval`)."""
from pathlib import Path
from workbench import evals


def test_checks_catch_each_kind_of_failure(tmp_path):
    t = {"checks": {"tools": ["make_short"], "any_tool": ["research", "web_search"], "files": ["exports/a.csv"],
                    "contains": ["canberra"], "not_contains": ["wrote exports/fake"], "max_seconds": 10}}
    steps = [{"tool": "make_short", "result": "wrote exports/fake.mp4"}]
    f = evals.check(t, "Sydney", steps, 12, tmp_path)
    assert "called none of ['research', 'web_search']" in f and "no file exports/a.csv" in f and "missing 'canberra'" in f
    assert "should not say 'wrote exports/fake'" in f and any("too slow" in x for x in f)
    (tmp_path / "exports").mkdir(); (tmp_path / "exports" / "a.csv").write_text("x")
    ok = evals.check(t, "Canberra [1]", [{"tool": "make_short", "result": "ok"}, {"tool": "research", "result": "..."}], 3, tmp_path)
    assert ok == []


def test_task_file_is_valid_and_skill_eval_runs_without_a_model(cfg):
    import shutil
    shutil.copytree(Path(__file__).resolve().parents[1] / "evals", cfg.root / "evals", dirs_exist_ok=True)
    tasks = evals.load_tasks(cfg)
    assert len(tasks) >= 5 and len({t["id"] for t in tasks}) == len(tasks)
    out = []
    r = evals.run(cfg, "skill_next_song", say=out.append)
    assert r["passed"] == 1 and "PASS" in out[0]
