from workbench import perf


def _call(model="m", load=0, total=2000, p_tok=300, p_ms=300, g_tok=100, g_ms=2000):
    ms = 1_000_000
    return {"total_duration": total * ms, "load_duration": load * ms, "prompt_eval_count": p_tok, "prompt_eval_duration": p_ms * ms,
            "eval_count": g_tok, "eval_duration": g_ms * ms}


def test_record_and_summary_flags_reloads_and_cpu_spill(cfg):
    for i in range(6):
        perf.record(cfg, "qwen3:8b", _call(load=4000 if i % 2 == 0 else 0, g_tok=100, g_ms=10000))      # 10 tok/s, reloads
    s = perf.summarize(perf.rows(cfg))
    assert "3 reloads" in s and "spilling" in s and "reloaded often" in s


def test_summary_of_healthy_model_has_no_warnings(cfg):
    for _ in range(5):
        perf.record(cfg, "qwen3:8b", _call())
    s = perf.summarize(perf.rows(cfg))
    assert "0 reloads" in s and "->" not in s and "50 tok/s" in s


def test_record_never_raises_on_garbage(cfg):
    perf.record(cfg, "m", {})
    perf.record(cfg, "m", {"total_duration": "x"})


def test_ollama_calls_are_recorded_and_use_one_context_size(cfg):
    import httpx
    from workbench.llm import Ollama
    seen = []
    def h(req):
        import json
        seen.append(json.loads(req.read())["options"])
        return httpx.Response(200, json={"message": {"content": "k"}, "total_duration": 5_000_000, "eval_count": 9, "eval_duration": 1})
    o = Ollama(cfg, httpx.Client(transport=httpx.MockTransport(h), base_url="http://x"))
    o.chat("hi"); o.message([{"role": "user", "content": "x"}], model="m")
    assert len({s["num_ctx"] for s in seen}) == 1 and seen[0]["num_predict"] == cfg.ollama.num_predict
    assert len(perf.rows(cfg)) == 2


def test_pick_prefers_throughput_but_rejects_spill_and_slow_streams():
    r = [{"n": 1, "ok": 1, "total_tok_s": 30, "per_stream_tok_s": 30, "spill": 0},
         {"n": 2, "ok": 2, "total_tok_s": 52, "per_stream_tok_s": 26, "spill": 0},
         {"n": 3, "ok": 3, "total_tok_s": 66, "per_stream_tok_s": 22, "spill": 0},
         {"n": 4, "ok": 4, "total_tok_s": 90, "per_stream_tok_s": 22, "spill": 0.4}]      # fastest on paper, but spills to RAM
    assert perf.pick(r) == 3
    assert perf.pick([{"n": 2, "ok": 2, "total_tok_s": 9, "per_stream_tok_s": 4, "spill": 0}]) == 1


def test_bench_runs_streams_concurrently(cfg):
    import threading, time
    live, peak = [0], [0]
    lock = threading.Lock()
    def post(body):
        with lock:
            live[0] += 1; peak[0] = max(peak[0], live[0])
        time.sleep(0.2)
        with lock:
            live[0] -= 1
        return {"eval_count": 100, "eval_duration": 2_000_000_000}
    r = perf.bench(cfg, "m", 3, post=post)
    assert peak[0] == 3 and r["ok"] == 3 and r["per_stream_tok_s"] == 50


def test_autotune_keeps_best_and_writes_config(cfg):
    (cfg.root / "config.yaml").write_text("jobs:\n  parallel: 2\n")
    table = {1: (30, 30, 0), 2: (55, 27, 0), 4: (80, 20, 0), 6: (85, 8, 0.5), 8: (60, 3, 0.9)}
    applied = []
    def fake_bench(c, model, n):
        t, s, sp = table[n]
        return {"n": n, "ok": n, "wall_s": 1, "total_tok_s": t, "per_stream_tok_s": s, "spill": sp}
    import time as _t
    orig = _t.sleep; _t.sleep = lambda s: None
    try:
        best = perf.autotune(cfg, apply_tune=lambda c, say=print: applied.append(c.jobs.parallel), bench_fn=fake_bench, say=lambda *_: None)
    finally:
        _t.sleep = orig
    assert best == 4 and applied[-1] == 4 and "parallel: 4" in (cfg.root / "config.yaml").read_text()


def test_observed_parallelism_detects_a_serial_ollama(cfg):
    import time
    now = time.time()
    def call(start, dur):                       # a call that began at `start` and lasted `dur` seconds
        perf.record(cfg, "m", {"total_duration": int(dur * 1e9)})
        rows = perf.rows(cfg); rows[-1]["t0"] = start; rows[-1]["ts"] = int(now)
        perf._file(cfg).write_text("\n".join(__import__("json").dumps(r) for r in rows) + "\n")
    for i in range(5):
        call(now - 60 + i * 10, 8)              # back to back, never overlapping
    assert perf.observed_parallel(cfg) == 1
    assert "one after another" in perf.concurrency_hint(cfg)["message"]
    call(now - 55, 30); call(now - 54, 30)      # now two really overlap
    assert perf.observed_parallel(cfg) >= 2 and perf.concurrency_hint(cfg)["message"] == ""
