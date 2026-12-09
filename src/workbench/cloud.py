"""Optional cloud / self-hosted models (Gemini, OpenAI, Groq, OpenRouter, Hugging Face, LM Studio, vLLM...).

Every one of them speaks the OpenAI chat-completions API, so ONE adapter covers all: it turns Ollama-style messages (images as
base64, tool calls with dict arguments, 'tool' results) into OpenAI format and the reply back, so the agent loop, tools, team mode
and vision work unchanged. The tools still run on THIS PC (apps, files, browser, video): the cloud model only decides what to do.

Settings live in data/memory/cloud.json (written by `wb cloud ...`, the UI or the assistant itself), never in code:
  {"provider": "gemini", "model": "gemini-flash-latest", "key": "...", "use_for": "all" | "big", "enabled": true, "base_url": ""}
use_for 'all' = every call goes to the cloud; 'big' = only the main/quality tier and team mode (quick chat stays local).
If the cloud fails (no internet, quota), the call falls back to the local model when Ollama has it."""
from __future__ import annotations
import base64
import json
import os
import re
import time
from pathlib import Path
import httpx
from .config import Config

PROVIDERS = {
    #  name:        (base_url, key env var, default model, where to get a key)
    "gemini":      ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-flash-latest",
                    "https://aistudio.google.com/apikey (free tier, sign in with your Google account)"),
    "openai":      ("https://api.openai.com/v1", "OPENAI_API_KEY", "", "https://platform.openai.com/api-keys (paid, separate from ChatGPT Plus)"),
    "groq":        ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b", "https://console.groq.com/keys (free plan, very fast)"),
    "openrouter":  ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "", "https://openrouter.ai/keys (one key, hundreds of models, some free)"),
    "huggingface": ("https://router.huggingface.co/v1", "HF_TOKEN", "", "https://huggingface.co/settings/tokens (free monthly credits)"),
    "custom":      ("http://localhost:1234/v1", "", "", "your own server: LM Studio, vLLM, llama.cpp server, a rented GPU..."),
}
PREFIX = "cloud:"          # model names like 'cloud:gemini/gemini-flash-latest' always go to the cloud
# Measured with a real key (2026-11-20): bigger Gemini models often answer 503 'high demand' or not at all for 45+ s, the 4.x ones
# were over quota on the free tier, and gemini-flash-lite-latest answered in ~2 s. So a busy/over-quota model hands over at once.
FALLBACK = {"gemini": ("gemini-flash-latest", "gemini-flash-lite-latest")}
# Best first. 'Connect' picks the first one that really answers for THIS key (free-tier quotas differ per key and per day),
# and if it later gets busy or over quota, the calls step down this list.
BEST = {"gemini": ("gemini-4-carbon", "gemini-4-hydrogen", "gemini-4-argon", "gemini-3.8-flash", "gemini-3.7-flash",
                   "gemini-flash-latest", "gemini-flash-lite-latest")}
TIMEOUT_S = 40.0


def _path(cfg: Config) -> Path:
    d = cfg.resolve(cfg.paths.memory)
    d.mkdir(parents=True, exist_ok=True)
    return d / "cloud.json"


def settings(cfg: Config) -> dict:
    try:
        d = json.loads(_path(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    prov = d.get("provider") if d.get("provider") in PROVIDERS else ""
    base, env, model, _ = PROVIDERS.get(prov, ("", "", "", ""))
    if not model and prov:                                  # every provider is usable right after connecting (no typing)
        model = (SUGGESTED.get(prov) or ("",))[0] if "SUGGESTED" in globals() else ""
    return {"provider": prov, "model": d.get("model") or model, "base_url": (d.get("base_url") or base).rstrip("/"),
            "key": d.get("key") or (os.environ.get(env, "") if env else ""), "use_for": d.get("use_for") if d.get("use_for") in ("all", "big") else "all",
            "enabled": bool(d.get("enabled", True)) and bool(prov)}


def save(cfg: Config, **changes) -> dict:
    p = _path(cfg)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    if "provider" in changes and changes["provider"] and changes["provider"] not in PROVIDERS:
        raise ValueError(f"unknown provider '{changes['provider']}'. Choose: {', '.join(PROVIDERS)}")
    if changes.get("provider") and changes["provider"] != d.get("provider"):
        d.pop("model", None)                                  # a new provider starts from its own default model
        if not changes.get("base_url"):
            d.pop("base_url", None)
    d.update({k: v for k, v in changes.items() if v is not None})
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    tmp.replace(p)
    return settings(cfg)


def active(cfg: Config) -> dict | None:
    s = settings(cfg)
    if not s["enabled"] or not s["model"] or (not s["key"] and s["provider"] != "custom"):
        return None
    return s


def label(cfg: Config) -> str:
    s = active(cfg)
    return f"{PREFIX}{s['provider']}/{s['model']}" if s else ""


def shown(cfg: Config, model: str) -> str:
    """The model name to SHOW for a call that was asked for `model` (real chat: Gemini answered but the card said qwen3.5:4b)."""
    if not model or model.startswith("skill"):
        return model
    try:
        s = route(cfg, model)
    except Exception:
        return model
    return f"{s['provider']}/{s['model']}" if s else model


def route(cfg: Config, model: str) -> dict | None:
    """The cloud settings to use for this call, or None = local Ollama."""
    if model.startswith(PREFIX):
        s = active(cfg) or settings(cfg)
        prov, _, name = model[len(PREFIX):].partition("/")
        if prov in PROVIDERS and prov != s["provider"]:
            base, env, _, _ = PROVIDERS[prov]
            s = {**s, "provider": prov, "base_url": base, "key": os.environ.get(env, "") if env else ""}
        return {**s, "model": name or s["model"]}
    s = active(cfg)
    if not s:
        return None
    if s["use_for"] == "all":
        return s
    big = {cfg.models.main.name, getattr(cfg.models, "quality", cfg.models.main).name}
    return s if model in big and model != cfg.models.fast.name else None


def with_user_turn(messages: list[dict]) -> list[dict]:
    """Ollama (qwen3.8 template) and most APIs refuse a request with no user message: 'no user query found in messages'."""
    if any(m.get("role") == "user" and (m.get("content") or m.get("images")) for m in messages):
        return messages
    return [*messages, {"role": "user", "content": "Continue with the task above."}]


# --------------------------------------------------------------------------- format conversion
def to_openai(messages: list[dict]) -> list[dict]:
    out, pending, n = [], [], 0
    for m in messages:
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            calls = []
            for c in m["tool_calls"]:
                f = c.get("function", c)
                n += 1
                cid = c.get("id") or f"call_{n}"
                args = f.get("arguments", {})
                call = {"id": cid, "type": "function", "function": {"name": f.get("name", ""),
                        "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)}}
                if c.get("extra_content"):                    # Gemini 3+: the thought signature MUST come back with the call
                    call["extra_content"] = c["extra_content"]
                calls.append(call)
                pending.append(cid)
            out.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
        elif role == "tool":
            cid = pending.pop(0) if pending else f"call_{n}"
            out.append({"role": "tool", "tool_call_id": cid, "content": str(m.get("content", ""))})
        elif m.get("images"):
            parts = [{"type": "text", "text": m.get("content") or ""}] + [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + (b if isinstance(b, str) else base64.b64encode(b).decode())}}
                for b in m["images"]]
            out.append({"role": role, "content": parts})
        else:
            out.append({"role": role, "content": m.get("content") or ""})
    if not any(m["role"] == "user" for m in out):              # some APIs (and Ollama) refuse a request without a user turn
        out.append({"role": "user", "content": "Continue."})
    return out


def from_openai(choice_msg: dict) -> dict:
    msg = {"role": "assistant", "content": choice_msg.get("content") or ""}
    calls = []
    for c in choice_msg.get("tool_calls") or []:
        f = c.get("function", {})
        try:
            args = json.loads(f.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        call = {"id": c.get("id"), "function": {"name": f.get("name", ""), "arguments": args}}
        if c.get("extra_content"):
            call["extra_content"] = c["extra_content"]                # kept so to_openai can send it back (Gemini thought_signature)
        calls.append(call)
    if calls:
        msg["tool_calls"] = calls
    return msg


# --------------------------------------------------------------------------- the call
def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout)


def message(cfg: Config, s: dict, messages: list[dict], *, tools=None, schema=None, json_mode=False,
            client: httpx.Client | None = None) -> dict:
    body: dict = {"model": s["model"], "messages": to_openai(messages)}
    if tools:
        body["tools"] = tools
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
    elif json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {s['key'] or 'none'}"}
    http = client or _client(TIMEOUT_S)
    t0 = time.time()
    chain = BEST.get(s["provider"], ())
    lower = list(chain[chain.index(s["model"]) + 1:]) if s["model"] in chain else []
    models_to_try = list(dict.fromkeys([s["model"]] + lower + list(FALLBACK.get(s["provider"], ()))))
    r = None
    for i, model in enumerate(models_to_try):
        body["model"] = model
        last = i == len(models_to_try) - 1
        try:
            for attempt in range(2):
                r = http.post(f"{s['base_url']}/chat/completions", json=body, headers=headers)
                if r.status_code == 400 and "response_format" in body:      # a server without structured output: plain JSON instructions
                    body.pop("response_format")
                    continue
                if r.status_code in (500, 502) and attempt == 0:
                    time.sleep(2)
                    continue
                break
        except httpx.TimeoutException:
            if last:
                raise RuntimeError(f"cloud {s['provider']}: '{model}' did not answer in {TIMEOUT_S:.0f} s (provider overloaded)") from None
            continue
        if r.status_code in (429, 503, 404) and not last:             # over quota / 'high demand' / retired: next model now
            continue
        break
    if r.status_code == 401 or r.status_code == 403:
        raise RuntimeError(f"cloud {s['provider']}: the API key was refused ({r.status_code}). Get one at {PROVIDERS[s['provider']][3]} "
                           "and run: wb cloud key <KEY>")
    if r.status_code >= 400:
        raise RuntimeError(f"cloud {s['provider']} {r.status_code} for '{s['model']}': {r.text[:300]}")
    d = r.json()
    try:
        from . import perf
        u = d.get("usage") or {}
        perf.record(cfg, f"{PREFIX}{s['provider']}/{s['model']}", {"eval_count": u.get("completion_tokens", 0),
                    "prompt_eval_count": u.get("prompt_tokens", 0), "total_duration": int((time.time() - t0) * 1e9)})
    except Exception:
        pass
    return from_openai(d["choices"][0]["message"])


NOT_CHAT = re.compile(r"embed|tts|image|imagen|veo|whisper|audio|moderation|dall-e|transcri|realtime|guard|aqa|lyria|robotics|"
                      r"computer-use|native-audio|live|search-preview|sora|babbage|davinci|instruct|antigravity|deep-research|banana|genie|decision|customtools", re.I)
SUGGESTED = {   # shown before a key is saved (the live list replaces it once the key works)
    "gemini": BEST["gemini"],
    "openai": ("gpt-5.5", "gpt-5.5-mini", "gpt-5-mini", "gpt-4.1-mini"),
    "groq": ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b", "llama-3.3-70b-versatile"),
    "openrouter": ("openrouter/auto", "google/gemini-flash-latest", "openai/gpt-oss-120b:free", "deepseek/deepseek-chat"),
    "huggingface": ("openai/gpt-oss-120b", "Qwen/Qwen3-Coder-480B-A35B-Instruct", "deepseek-ai/DeepSeek-V3"),
    "custom": (),
}


def models(cfg: Config, provider: str = "", key: str = "", client: httpx.Client | None = None) -> list[str]:
    """Chat model ids the provider offers for this key (GET /models), best-known first, without image/voice/embedding models.
    No key (or the list call fails): the SUGGESTED names, so the user picks from a list and never has to type an id."""
    s = settings(cfg)
    prov = provider or s["provider"]
    if prov not in PROVIDERS:
        return []
    base = s["base_url"] if prov == s["provider"] else PROVIDERS[prov][0].rstrip("/")
    env = PROVIDERS[prov][1]
    k = key or (s["key"] if prov == s["provider"] else (os.environ.get(env, "") if env else ""))
    live: list[str] = []
    if k or prov == "custom":
        try:
            http = client or _client(20)
            r = http.get(f"{base}/models", headers={"Authorization": f"Bearer {k or 'none'}"})
            if r.status_code == 200:
                live = [str(m.get("id", "")).removeprefix("models/") for m in r.json().get("data", [])]
        except httpx.HTTPError:
            pass
    ids = [m for m in live if m and not NOT_CHAT.search(m)] or list(SUGGESTED.get(prov, ()))
    first = [m for m in BEST.get(prov, ()) if m in ids]
    return first + sorted(m for m in ids if m not in first)


def resolve_model(cfg: Config, text: str, provider: str = "", client: httpx.Client | None = None) -> str:
    """'3', 'flash lite', 'gemini 4 carbon', 'carbon' -> the real model id from the provider's list (the user may mistype)."""
    t = (text or "").strip()
    if not t or t.lower() == "auto":
        return ""
    ids = models(cfg, provider, client=client)
    if t.isdigit() and 1 <= int(t) <= len(ids):
        return ids[int(t) - 1]
    if t in ids:
        return t
    words = re.findall(r"[a-z0-9.]+", t.lower())
    hits = [m for m in ids if all(w in m.lower() for w in words)]
    if hits:
        best = BEST.get(provider or settings(cfg)["provider"], ())
        return min(hits, key=lambda m: (m not in best, len(m)))   # ranked ones first: 'flash lite' -> gemini-flash-lite-latest
    import difflib
    close = difflib.get_close_matches(t.lower(), [m.lower() for m in ids], 1, 0.5)
    return next((m for m in ids if m.lower() == close[0]), t) if close else t


def test(cfg: Config) -> str:
    s = active(cfg)
    if not s:
        st = settings(cfg)
        if not st["provider"]:
            return "no cloud provider set. Run: wb cloud set gemini   (then: wb cloud key <KEY>)"
        return f"{st['provider']}: missing API key. Get one at {PROVIDERS[st['provider']][3]}, then: wb cloud key <KEY>"
    t0 = time.time()
    m = message(cfg, s, [{"role": "user", "content": "Reply with exactly: OK"}])
    return f"{s['provider']}/{s['model']} answered {m.get('content', '').strip()[:40]!r} in {time.time() - t0:.1f} s"


def pick_best(cfg: Config, timeout: float = 25.0, client: httpx.Client | None = None) -> str:
    """Try the provider's models best-first and keep the first that answers for this key (real: gemini-4-carbon was over the
    free quota, flash-latest answered). Saves and returns the model; '' when the provider has no list."""
    s = active(cfg)
    if not s:
        return ""
    from concurrent.futures import ThreadPoolExecutor
    http = client or _client(timeout)
    chain = list(BEST.get(s["provider"], ()))
    if not chain:                                          # any other provider: its own model list (best-known first), top 8
        try:
            chain = models(cfg, client=client)[:8]
        except Exception:
            chain = list(SUGGESTED.get(s["provider"], ()))
    if not chain:
        return ""

    def ok(m: str) -> bool:
        try:
            r = http.post(f"{s['base_url']}/chat/completions", headers={"Authorization": f"Bearer {s['key']}"},
                          json={"model": m, "messages": [{"role": "user", "content": "Reply with exactly: OK"}]})
            return r.status_code == 200
        except httpx.HTTPError:
            return False
    with ThreadPoolExecutor(len(chain)) as ex:              # all at once: ~one timeout in total instead of one per model
        works = list(ex.map(ok, chain))
    for m, good in zip(chain, works):
        if good:
            save(cfg, model=m)
            return m
    return ""


def free_gpu(cfg: Config) -> None:
    """Cloud for every task: unload the local models so the GPU is free for the user (and for video rendering)."""
    s = active(cfg)
    if not s or s["use_for"] != "all":
        return
    try:
        http = httpx.Client(base_url=cfg.ollama.url, timeout=5)
        for m in http.get("/api/ps").json().get("models", []):
            http.post("/api/generate", json={"model": m["name"], "keep_alive": 0})
    except Exception:
        pass


def slots(cfg: Config, kind: str = "jobs") -> int:
    """How many tasks (kind='jobs') or team specialists (kind='team') may run at once. Local: what the GPU can serve. Cloud for every
    task: the provider serves requests side by side, so the GPU is no longer the limit (real: one Gemini task waited for another)."""
    sec = cfg.jobs if kind == "jobs" else cfg.team
    n = max(1, sec.parallel)
    try:
        s = active(cfg)
    except Exception:
        s = None
    return max(n, sec.cloud_parallel) if s and s["use_for"] == "all" else n
