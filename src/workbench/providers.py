"""Cloud connectors as classes: one place that says what each service can do and how.

    Provider (OpenAI-compatible chat, tools, vision)          -> OpenAIProvider, GroqProvider, OpenRouterProvider,
      |                                                          HuggingFaceProvider, CustomProvider (LM Studio, vLLM...)
      +-- GeminiProvider (+ video understanding, speech-to-text, images, live Google Search)

Every feature asks the ACTIVE provider for a capability instead of checking provider names itself:

    p = providers.active(cfg)
    if p and p.can("video"): info = p.analyse_video(...)

Adding a new service = one subclass + @register. The module-level functions in cloud.py / video_brain.py / stt_cloud.py /
imagegen.py / tools/news.py stay the implementation; these classes are the structure on top (no behaviour change)."""
from __future__ import annotations
from pathlib import Path
from .config import Config

REGISTRY: dict[str, type["Provider"]] = {}


def register(cls: type["Provider"]) -> type["Provider"]:
    REGISTRY[cls.name] = cls
    return cls


class Provider:
    """capabilities: chat, tools, vision, frames (video understanding from frame sheets: every vision model), video (the whole
    video natively), stt (speech-to-text), image (pictures), search (live web search), motion (image-to-video)."""
    name = "base"
    capabilities: frozenset[str] = frozenset({"chat", "tools", "vision", "frames"})

    def __init__(self, cfg: Config, settings: dict):
        self.cfg, self.settings = cfg, settings

    # -- what it can do
    def can(self, capability: str) -> bool:
        return capability in self.capabilities

    @property
    def model(self) -> str:
        return self.settings.get("model", "")

    # -- chat (OpenAI-compatible): the agent loop, team mode and quick chat go through this
    def chat(self, messages: list[dict], *, tools=None, schema=None, json_mode: bool = False) -> dict:
        from . import cloud
        return cloud.message(self.cfg, self.settings, messages, tools=tools, schema=schema, json_mode=json_mode)

    def models(self) -> list[str]:
        from . import cloud
        return cloud.models(self.cfg, self.name)

    def test(self) -> str:
        from . import cloud
        return cloud.test(self.cfg)

    # -- optional features: subclasses that `can()` them override these
    def analyse_video(self, src: Path, work: Path, dur: float, game: str = "") -> dict | None:
        return None

    def transcribe(self, path: str | Path, language: str | None = None, keep_unclear: bool = False) -> dict | None:
        return None

    def image(self, prompt: str, out: Path, aspect: str = "9:16", refs: list[Path] | None = None) -> Path | None:
        return None

    def live_search(self, ctx, query: str, window: str = "week") -> dict | None:
        return None

    def animate(self, image: Path, prompt: str, out: Path, seconds: float = 4.0, refs: list[Path] | None = None,
                vertical: bool = True) -> Path | None:
        return None

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.model}>"


@register
class GeminiProvider(Provider):
    name = "gemini"
    capabilities = frozenset({"chat", "tools", "vision", "video", "stt", "image", "search", "motion", "frames"})

    def analyse_video(self, src, work, dur, game=""):
        from . import video_brain
        return video_brain.analyse(self.cfg, src, work, dur, game)

    def transcribe(self, path, language=None, keep_unclear=False):
        from . import stt_cloud
        return stt_cloud.transcribe(self.cfg, path, language, keep_unclear)

    def image(self, prompt, out, aspect="9:16", refs=None):
        from . import imagegen
        return imagegen.gemini_image(self.cfg, prompt, out, aspect, refs=refs)

    def live_search(self, ctx, query, window="week"):
        from .tools import news
        return news.grounded(ctx, query, window)

    def animate(self, image, prompt, out, seconds=4.0, refs=None, vertical=True):
        from . import videogen
        return videogen.omni_clip(self.cfg, prompt, out, image=image, refs=refs, seconds=int(round(seconds)),
                                  aspect="9:16" if vertical else "16:9")


class WhisperAPIMixin:
    """OpenAI-compatible /audio/transcriptions (OpenAI whisper-1, Groq whisper-large-v3): segments with timestamps."""
    stt_model = "whisper-1"

    def transcribe(self, path, language=None, keep_unclear=False):
        import httpx
        from .stt_cloud import _opus
        audio = _opus(Path(path))
        if len(audio) > 24_000_000:                       # API limit 25 MB: local Whisper for very long audio
            return None
        data = {"model": self.stt_model, "response_format": "verbose_json", "temperature": "0"}
        if language:
            data["language"] = language
        r = httpx.post(f"{self.settings['base_url']}/audio/transcriptions", headers={"Authorization": f"Bearer {self.settings['key']}"},
                       data=data, files={"file": ("audio.ogg", audio, "audio/ogg")}, timeout=300)
        if r.status_code != 200:
            raise RuntimeError(f"{self.name} transcription {r.status_code}: {r.text[:200]}")
        d = r.json()
        segs = [{"start": float(x.get("start", 0)), "end": float(x.get("end", 0)), "text": str(x.get("text", "")).strip()}
                for x in d.get("segments") or [] if str(x.get("text", "")).strip()]
        text = (d.get("text") or " ".join(x["text"] for x in segs)).strip()
        if not segs and text:
            segs = [{"start": 0.0, "end": float(d.get("duration") or 0), "text": text}]
        lang = (language or d.get("language") or "")[:5].lower()
        return {"text": text, "segments": segs, "language": {"urdu": "ur", "hindi": "hi", "english": "en"}.get(lang, lang),
                "probability": 1.0 if text else 0.0, "engine": f"{self.name}/{self.stt_model}"}


@register
class OpenAIProvider(WhisperAPIMixin, Provider):
    name = "openai"
    capabilities = frozenset({"chat", "tools", "vision", "stt", "image", "frames"})
    stt_model = "whisper-1"

    def image(self, prompt, out, aspect="9:16", refs=None):
        import base64
        import httpx
        size = "1024x1536" if aspect == "9:16" else "1536x1024" if aspect == "16:9" else "1024x1024"
        r = httpx.post(f"{self.settings['base_url']}/images/generations", headers={"Authorization": f"Bearer {self.settings['key']}"},
                       json={"model": "gpt-image-1", "prompt": prompt, "size": size, "n": 1}, timeout=300)
        if r.status_code != 200:
            return None
        item = (r.json().get("data") or [{}])[0]
        if item.get("b64_json"):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(base64.b64decode(item["b64_json"]))
            return out
        if item.get("url"):
            img = httpx.get(item["url"], timeout=120)
            if img.status_code == 200:
                out.write_bytes(img.content)
                return out
        return None


@register
class GroqProvider(WhisperAPIMixin, Provider):
    name = "groq"
    capabilities = frozenset({"chat", "tools", "vision", "stt", "frames"})
    stt_model = "whisper-large-v3"


@register
class OpenRouterProvider(Provider):
    name = "openrouter"


@register
class HuggingFaceProvider(Provider):
    name = "huggingface"


@register
class CustomProvider(Provider):
    """Your own OpenAI-compatible server (LM Studio, vLLM, llama.cpp server, a rented GPU)."""
    name = "custom"
    capabilities = frozenset({"chat", "tools", "frames"})


def get(cfg: Config, name: str | None = None) -> Provider | None:
    """The provider for `name` (default: the one in the cloud settings), whether it is switched on or not."""
    from . import cloud
    s = cloud.settings(cfg)
    cls = REGISTRY.get(name or s["provider"])
    return cls(cfg, s) if cls else None


def active(cfg: Config) -> Provider | None:
    """The provider doing the thinking right now (switched on, with a key), else None = local Ollama only."""
    from . import cloud
    s = cloud.active(cfg)
    if not s:
        return None
    cls = REGISTRY.get(s["provider"])
    return cls(cfg, s) if cls else None


def summary(cfg: Config) -> str:
    p = active(cfg)
    if not p:
        return "local only (Ollama)"
    return f"{p.name} / {p.model}: " + ", ".join(sorted(p.capabilities))
