"""Thin Ollama client: chat, vision, tool-calling messages, installed-model listing."""
from __future__ import annotations
import base64
from pathlib import Path
import httpx
from .config import Config


class Ollama:
    def __init__(self, cfg: Config, client: httpx.Client | None = None):
        self.cfg = cfg
        self.o = cfg.ollama
        self.http = client or httpx.Client(base_url=self.o.url, timeout=900)

    def _req(self, method: str, path: str, **kw) -> httpx.Response:
        """Every call goes through here: if Ollama is not answering (app closed, PC just booted), START it and retry once,
        instead of failing the task with 'Ollama is not running' / WinError 10061."""
        try:
            return self.http.request(method, path, **kw)
        except httpx.ConnectError:
            from .services import ensure_ollama
            if not ensure_ollama(self.cfg):
                raise RuntimeError("Ollama is not running and could not be started automatically. Install it from "
                                   "https://ollama.com (after that the assistant starts it by itself).") from None
            return self.http.request(method, path, **kw)

    # --- low level: full message dict (supports tool_calls) -------------------
    def message(self, messages: list[dict], *, model: str, tools: list[dict] | None = None,
                think: bool = False, json_mode: bool = False, num_ctx: int | None = None, schema: dict | None = None) -> dict:
        """schema: a JSON Schema the reply MUST follow (Ollama constrains the tokens): small models cannot return broken JSON.
        With a cloud provider switched on (cloud.py), the call goes there instead; if the internet/provider is down it falls
        back to the local model when that is installed."""
        from . import cloud
        if (s := cloud.route(self.cfg, model)) is not None:
            try:
                return cloud.message(self.cfg, s, messages, tools=tools, schema=schema, json_mode=json_mode)
            except (httpx.HTTPError, RuntimeError) as e:
                if model.startswith(cloud.PREFIX) or "key was refused" in str(e):
                    raise
                try:
                    if model not in self._local_installed():
                        raise e
                except httpx.HTTPError:
                    raise e from None
        if model.startswith(cloud.PREFIX):
            raise RuntimeError("cloud model selected but no cloud provider is set up. Run: wb cloud set gemini, then wb cloud key <KEY>")
        messages = cloud.with_user_turn(messages)                     # Ollama 500 'no user query found in messages' (real run)
        body: dict = {
            "model": model, "messages": messages, "stream": False, "think": think,
            "keep_alive": self.o.keep_alive,
            # ONE context size for every call: Ollama reloads the whole model whenever num_ctx differs from the loaded one
            "options": {"num_ctx": num_ctx or self.o.num_ctx, "num_predict": self.o.num_predict},
        }
        if tools:
            body["tools"] = tools
        if schema:
            body["format"] = schema
        elif json_mode:
            body["format"] = "json"
        try:
            r = self._req("POST", "/api/chat", json=body)
            if r.status_code == 400 and "think" in r.text.lower():
                body.pop("think", None)          # some models reject the field entirely
                r = self._req("POST", "/api/chat", json=body)
        except httpx.ConnectError as e:
            raise RuntimeError("Ollama started but is not answering yet. Try again in a few seconds.") from e
        except httpx.ReadTimeout as e:
            raise RuntimeError(f"Ollama took too long on '{model}' (it may be swapping from disk or spilling to CPU). "
                               "Try a smaller model or close other GPU apps.") from e
        if r.status_code == 404:
            raise RuntimeError(f"model '{model}' is not installed. Run: ollama pull {model}")
        if r.status_code >= 500 and "repeat" in r.text.lower():        # "token repeat limit reached": the model looped
            body["options"] = {**body["options"], "repeat_penalty": 1.25, "temperature": 0.6, "num_predict": min(self.o.num_predict, 1200)}
            r = self._req("POST", "/api/chat", json=body)              # one retry with anti-repeat settings
        if r.status_code >= 500 and "no user query" in r.text.lower():  # qwen3.8 template after several tool turns (real run, 27b)
            body["messages"] = [*messages, {"role": "user", "content": "Continue with the task above: use the tool results and finish it."}]
            r = self._req("POST", "/api/chat", json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"Ollama {r.status_code} for model '{model}': {r.text[:300]}")
        d = r.json()
        from . import perf
        perf.record(self.cfg, model, d)
        return d["message"]

    # --- convenience ----------------------------------------------------------
    def chat(self, prompt: str, *, system: str | None = None, model: str | None = None,
             images: list[str | Path] | None = None, think: bool = False,
             json_mode: bool = False, schema: dict | None = None) -> str:
        msgs: list[dict] = []
        if system:
            msgs.append({"role": "system", "content": system})
        user: dict = {"role": "user", "content": prompt}
        if images:
            user["images"] = [base64.b64encode(Path(p).read_bytes()).decode() for p in images]
        msgs.append(user)
        name = model or self.cfg.default_model
        m = self.message(msgs, model=name, think=think, json_mode=json_mode, **({"schema": schema} if schema else {}))
        return m.get("content", "")

    def vision(self, prompt: str, images: list[str | Path], **kw) -> str:
        return self.chat(prompt, images=images, model=self.cfg.models.vision.name, **kw)

    def _local_installed(self) -> set[str]:
        r = self._req("GET", "/api/tags")
        r.raise_for_status()
        return {m["name"] for m in r.json().get("models", [])}

    def installed(self) -> set[str]:
        """Local models, plus - when a cloud provider is on - the configured model names it stands in for (so routing works
        even on a PC without Ollama or without the big models)."""
        from . import cloud
        s = cloud.active(self.cfg)
        try:
            names = self._local_installed()
        except (httpx.HTTPError, RuntimeError):
            if not s:
                raise
            names = set()
        if s:
            tiers = [self.cfg.models.main, self.cfg.models.quality] if s["use_for"] == "big" else \
                [self.cfg.models.fast, self.cfg.models.main, self.cfg.models.vision, self.cfg.models.quality, self.cfg.models.chat]
            names |= {t.name for t in tiers} | {cloud.label(self.cfg)}
        return names

    def loaded(self) -> list[str]:
        r = self._req("GET", "/api/ps")
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]

    def unload_all(self) -> None:
        for name in self.loaded():
            self.http.post("/api/generate", json={"model": name, "keep_alive": 0})

    _warmed: set = set()

    def warm_once(self, name: str) -> None:
        """Warm in the background, at most once per process per model (UI and floating mic both ask for it)."""
        import threading
        from . import cloud
        s = cloud.active(self.cfg)
        if name in Ollama._warmed or (s and s["use_for"] == "all"):      # cloud does every task: keep the GPU free
            return
        Ollama._warmed.add(name)
        threading.Thread(target=self.warm, args=(name,), daemon=True).start()

    def warm(self, name: str) -> None:
        """Load a model into VRAM now (empty prompt) so the first real request has no cold start."""
        try:
            self.http.post("/api/generate", json={"model": name, "keep_alive": self.o.keep_alive}, timeout=120)
        except Exception:
            pass


def chat_json(llm, prompt: str, *, system: str, schema: dict | None = None, model: str | None = None, **kw) -> dict:
    """A JSON answer as a dict. With `schema`, Ollama constrains the tokens to it (small models cannot return broken or
    differently-shaped JSON); clients that do not support `schema` (tests, other backends) get plain JSON mode. Never raises
    for bad JSON: returns {} so every caller keeps a safe default."""
    import json
    import re
    try:
        raw = llm.chat(prompt, system=system, model=model, think=False, json_mode=True, schema=schema, **kw)
    except TypeError:
        raw = llm.chat(prompt, system=system, model=model, think=False, json_mode=True, **kw)
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


def obj(props: dict, required: list[str] | None = None) -> dict:
    """Tiny JSON-Schema builder: obj({"score": INT, "what": STR})."""
    return {"type": "object", "properties": props, "required": required if required is not None else list(props)}


STR, INT, NUM, BOOL = {"type": "string"}, {"type": "integer"}, {"type": "number"}, {"type": "boolean"}


def arr(item: dict) -> dict:
    return {"type": "array", "items": item}
