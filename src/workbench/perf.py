"""Where does the time go? Every Ollama call records its own timings (load / prompt / generation), `wb perf` explains them,
and `wb autotune` measures how many tasks your GPU really runs at once and picks the best setting.

Typical findings this makes visible:
- load_ms high on many calls  -> the model keeps being reloaded (swapping between models, or the context size changed)
- decode tok/s far below ~25  -> the model spilled out of VRAM into RAM/CPU (too many parallel slots or too large a context)
- prompt ms high              -> long prompts re-read from scratch every step"""
from __future__ import annotations
import json
import statistics
import threading
import time
import httpx
from . import locks, tune
from .config import Config

RELOAD_MS = 800


def _file(cfg: Config):
    return cfg.resolve(cfg.paths.memory) / "perf.jsonl"


def record(cfg: Config, model: str, d: dict) -> None:
    """d = Ollama's response JSON (durations are nanoseconds). Never raises: measuring must not break a task."""
    try:
        row = {"ts": int(time.time()), "t0": round(time.time() - d.get("total_duration", 0) / 1e9, 2), "model": model, "total_ms": int(d.get("total_duration", 0) / 1e6),
               "load_ms": int(d.get("load_duration", 0) / 1e6), "p_tok": int(d.get("prompt_eval_count", 0)),
               "p_ms": int(d.get("prompt_eval_duration", 0) / 1e6), "g_tok": int(d.get("eval_count", 0)),
               "g_ms": int(d.get("eval_duration", 0) / 1e6)}
        p = _file(cfg)
        p.parent.mkdir(parents=True, exist_ok=True)
        with locks.file_lock(p.with_suffix(".lock"), timeout=1):
            lines = p.read_text(encoding="utf-8").splitlines()[-399:] if p.exists() else []
            lines.append(json.dumps(row))
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass


def rows(cfg: Config, n: int = 120) -> list[dict]:
    p = _file(cfg)
    out: list[dict] = []
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines()[-n:]:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def summarize(data: list[dict]) -> str:
    if not data:
        return "No timings yet. Run a few tasks, then try again."
    lines = []
    for model in sorted({r["model"] for r in data}):
        r = [x for x in data if x["model"] == model]
        reloads = sum(1 for x in r if x["load_ms"] >= RELOAD_MS)
        g = [x["g_tok"] / (x["g_ms"] / 1000) for x in r if x["g_ms"] > 200 and x["g_tok"] > 8]
        pf = [x["p_tok"] / (x["p_ms"] / 1000) for x in r if x["p_ms"] > 100 and x["p_tok"] > 50]
        lines.append(f"{model}: {len(r)} calls, avg {statistics.mean(x['total_ms'] for x in r) / 1000:.1f}s total, "
                     f"{reloads} reloads (avg load {statistics.mean(x['load_ms'] for x in r if x['load_ms'] >= RELOAD_MS) / 1000 if reloads else 0:.1f}s), "
                     f"decode {statistics.median(g):.0f} tok/s" if g else f"{model}: {len(r)} calls")
        if g:
            lines[-1] += f", prompt {statistics.median(pf):.0f} tok/s" if pf else ""
            if statistics.median(g) < 15:
                lines.append("  -> decode is slow: the model is probably spilling into RAM. Lower jobs.parallel or ollama.num_ctx, close GPU apps, then run `wb autotune`.")
        if reloads > len(r) * 0.25:
            lines.append("  -> the model is reloaded often. Something keeps swapping models or changing the context size; use ONE main model (try models.main: qwen3-vl:8b).")
    return "\n".join(lines)


def observed_parallel(cfg: Config, window_s: int = 600) -> int | None:
    """Highest number of model calls that really ran at the same time recently (None = not enough data yet).
    If tasks overlap in time but this stays 1, Ollama is serving one request at a time and everything queues inside it."""
    now = time.time()
    iv = [(r["t0"], r["t0"] + r["total_ms"] / 1000) for r in rows(cfg, 200) if r.get("t0") and now - r["ts"] < window_s and r["total_ms"] > 300]
    if len(iv) < 4:
        return None
    ev = sorted([(a, 1) for a, _ in iv] + [(b, -1) for _, b in iv])
    cur = best = 0
    for _, d in ev:
        cur += d
        best = max(best, cur)
    return best


def concurrency_hint(cfg: Config) -> dict:
    """What the UI shows: configured vs observed parallelism, and what to do about a mismatch."""
    want, seen = cfg.jobs.parallel, observed_parallel(cfg)
    msg = ""
    if seen is not None and want > 1 and seen < 2:
        msg = "Tasks are running one after another inside Ollama (it is serving 1 request at a time). Run speed.bat once, then restart Ollama."
    return {"configured": want, "observed": seen, "message": msg}


# ------------------------------------------------------------------------------------------------ benchmark
def _spill(cfg: Config) -> float:
    """Share of the loaded model living outside VRAM (0 = fully on the GPU)."""
    try:
        r = httpx.get(cfg.ollama.url + "/api/ps", timeout=5).json().get("models", [])
        size = sum(m.get("size", 0) for m in r)
        vram = sum(m.get("size_vram", 0) for m in r)
        return 0.0 if not size else max(0.0, 1 - vram / size)
    except Exception:
        return 0.0


def bench(cfg: Config, model: str, n: int, tokens: int = 100, post=None) -> dict:
    """Run n identical generations AT THE SAME TIME; report per-stream and total tokens/second."""
    post = post or (lambda body: httpx.post(cfg.ollama.url + "/api/chat", json=body, timeout=600).json())
    out: list[dict] = []

    def one(i: int) -> None:
        body = {"model": model, "stream": False, "think": False, "keep_alive": cfg.ollama.keep_alive,
                "messages": [{"role": "user", "content": f"Write a detailed explanation (variant {i}) of how a bicycle works."}],
                "options": {"num_ctx": cfg.ollama.num_ctx, "num_predict": tokens, "temperature": 0.7}}
        try:
            out.append(post(body))
        except Exception as e:
            out.append({"error": str(e)})
    t0 = time.time()
    ts = [threading.Thread(target=one, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    wall = time.time() - t0
    ok = [d for d in out if "error" not in d]
    gen = sum(d.get("eval_count", 0) for d in ok)
    per = [d["eval_count"] / (d["eval_duration"] / 1e9) for d in ok if d.get("eval_duration")]
    decode = max((d.get("eval_duration", 0) for d in ok), default=0) / 1e9      # generation time only: model load / prompt time must not hide the real throughput
    return {"n": n, "ok": len(ok), "wall_s": wall, "total_tok_s": gen / (decode or wall) if (decode or wall) else 0.0,
            "per_stream_tok_s": statistics.mean(per) if per else 0.0, "spill": _spill(cfg)}


def pick(results: list[dict], min_stream: float = 12.0) -> int:
    """Best parallelism: highest total throughput where every stream still feels fast and nothing spilled out of VRAM."""
    good = [r for r in results if r["ok"] == r["n"] and r["spill"] < 0.03 and r["per_stream_tok_s"] >= min_stream]
    return max(good, key=lambda r: r["total_tok_s"])["n"] if good else 1


def autotune(cfg: Config, levels=(1, 2, 4, 6, 8), apply_tune=tune.apply, bench_fn=bench, say=print, write_cfg=None) -> int:
    """Try each parallel level for real (restarting Ollama with that OLLAMA_NUM_PARALLEL), then keep the best."""
    results = []
    model = (cfg.models.fast if cfg.router.prefer_small else cfg.models.main).name
    for n in levels:
        cfg.jobs.parallel = n
        apply_tune(cfg, say=lambda *_: None)
        time.sleep(3)
        try:
            httpx.post(cfg.ollama.url + "/api/generate", json={"model": model, "keep_alive": cfg.ollama.keep_alive}, timeout=180)
        except Exception:
            pass
        r = bench_fn(cfg, model, n)
        results.append(r)
        say(f"parallel {n}: {r['total_tok_s']:.0f} tok/s total, {r['per_stream_tok_s']:.0f} tok/s per task, "
            f"{'SPILLS to RAM' if r['spill'] >= 0.03 else 'fits in VRAM'}")
    best = pick(results)
    cfg.jobs.parallel = best
    apply_tune(cfg, say=lambda *_: None)
    (write_cfg or write_parallel)(cfg, best)
    say(f"\nBest: {best} tasks at once. Saved to config.yaml and Ollama restarted with OLLAMA_NUM_PARALLEL={best}.")
    return best


def write_parallel(cfg: Config, n: int) -> None:
    import re
    p = cfg.root / "config.yaml"
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    if re.search(r"^\s*parallel:\s*\d+", text, re.M):
        text = re.sub(r"^(\s*parallel:\s*)\d+", rf"\g<1>{n}", text, count=1, flags=re.M)
    else:
        text += f"\njobs:\n  parallel: {n}\n"
    p.write_text(text, encoding="utf-8")
