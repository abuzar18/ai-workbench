from __future__ import annotations
import os
from pathlib import Path
from typing import Literal
import yaml
from pydantic import BaseModel


class OllamaCfg(BaseModel):
    url: str = "http://localhost:11434"
    keep_alive: str = "30m"   # keep the model in VRAM: a cold load costs 5-10 s on the first voice task
    num_ctx: int = 6144       # the SAME for every call (a different size makes Ollama reload the model). Each parallel task needs its own slice of VRAM
    num_predict: int = 1500   # cap runaway answers


class ModelEntry(BaseModel):
    name: str
    vision: bool = False
    slow: bool = False


class ModelsCfg(BaseModel):
    fast: ModelEntry = ModelEntry(name="qwen3.5:4b", vision=True)
    main: ModelEntry = ModelEntry(name="qwen3:8b")
    vision: ModelEntry = ModelEntry(name="qwen3.5:4b", vision=True)   # same small model: no swap. Use "qwen3-vl:8b" for sharper screen reading
    quality: ModelEntry = ModelEntry(name="qwen3.8:27b", vision=True, slow=True)
    chat: ModelEntry = ModelEntry(name="qwen3.5:4b")   # light model for plain conversation (swap for any small model, e.g. qwen3:1.7b)


class RouterCfg(BaseModel):
    use_llm: bool = True      # used only when no keyword matches (covers Urdu/Hindi/Roman Urdu/etc.)
    allow_slow: bool = False
    prefer_small: bool = True   # speed profile: use the small model (fast tier) for everything except hard tasks; keeps ONE model in VRAM so 6+ tasks fit and nothing swaps
    big_agents: list[str] = ["shorts_editor"]   # these keep the big model even in the speed profile: the 4B model faked video edits (claimed cuts it never made)


class FastLaneCfg(BaseModel):
    enabled: bool = True
    model: Literal["main", "fast"] = "fast"   # on 8 GB the 4B and 8B cannot both stay loaded; swapping costs more than it saves
    max_chars: int = 220                      # longer requests are always real tasks


class JobsCfg(BaseModel):
    parallel: int = 6     # tasks that run at the same time (also set OLLAMA_NUM_PARALLEL to the same number; see README)
    cloud_parallel: int = 12  # with a cloud brain for every task the GPU is not the limit: this many tasks at once (provider rate limits apply)


class TeamCfg(BaseModel):
    enabled: bool = True        # big / multi-part tasks: planner -> prompt engineer -> parallel specialists -> reviewer (orchestrator.py)
    min_chars: int = 260        # a request this long always gets a team; shorter ones only when they name several steps
    max_subtasks: int = 5
    parallel: int = 3           # specialists at the same time (Ollama serves them side by side)
    cloud_parallel: int = 6     # specialists at the same time when a cloud model does every task
    max_steps: int = 12         # tool steps per specialist


class AgentsCfg(BaseModel):
    max_steps: int = 8
    lessons_chars: int = 1200


class PathsCfg(BaseModel):
    workspace: str = "data/workspace"
    runs: str = "data/runs"
    memory: str = "data/memory"
    agents: str = "agents"


class VoiceCfg(BaseModel):
    unload_after_s: int = 600     # free the speech model's RAM after this many idle seconds (it reloads when you speak)
    stt_model: str = "small"
    stt_device: str = "auto"       # auto = GPU if it works (about 10x faster), else CPU with stt_cpu_model
    stt_cpu_model: str = "small"  # used on CPU: the big turbo encoder is slow without a GPU
    stt_compute: str = "int8"
    language: str | None = None
    allowed_languages: list[str] = ["ur", "hi", "en", "pa", "ar"]  # what the user speaks: a detected language outside this list (e.g. Danish for short Urdu clips) is re-done with the best of these
    stt: str = "auto"    # auto = Gemini when connected (more accurate), else local Whisper | cloud | local
    tts_backend: str = "auto"
    piper_model: str | None = None
    silence_s: float = 0.9
    max_record_s: int = 30
    speak_max_chars: int = 700
    stt_beam: int = 5             # accuracy (1 = fastest)
    min_voiced_s: float = 0.6     # ignore sounds shorter than this (coughs, clicks, keyboard)
    min_level: float = 0.02       # speech must be louder than this (0-1); raise it in a noisy room
    min_confidence: float = 0.55  # drop transcripts whose language guess is weaker than this
    kokoro_voice: str = "af_heart"
    tts_rate: int = 175           # words per minute for the system voice
    wake_word: str = ""        # e.g. "jarvis": the overlay then acts only on sentences that start with it


class VideoCfg(BaseModel):
    encoder: str = "auto"          # auto = h264_nvenc on an NVIDIA GPU (probed), else libx264


class ShortsCfg(BaseModel):
    require_license_basis: bool = True
    max_source_audio_ratio: float = 0.40


class McpCfg(BaseModel):
    servers: dict[str, dict] = {}   # name -> {command, args, env} (stdio) or {url, headers} (HTTP); more via `wb mcp add` (data/memory/mcp_servers.json)


class ComfyCfg(BaseModel):
    path: str = "data/comfyui"     # where `wb setup --comfyui` installs it
    port: int = 8188


class ComputerCfg(BaseModel):
    enabled: bool = True
    mode: Literal["ask", "trusted"] = "ask"   # trusted = no confirmations, deny list, budget or allowlist
    media_dirs: list[str] = []      # extra folders import_file may search (e.g. E:/Clips)
    chrome_profile: str = ""        # Chrome profile to open (name, email or "Profile 3"); empty = the one used last. Never the picker
    max_actions: int = 25            # per task; the budget resets on each new task
    shot_max_width: int = 1280
    apps: dict[str, str] = {
        "notepad": "notepad.exe", "calculator": "calc.exe", "explorer": "explorer.exe",
        "chrome": "chrome.exe", "edge": "msedge.exe", "vscode": "code", "paint": "mspaint.exe",
        "word": "winword.exe", "excel": "excel.exe",
        "spotify": "spotify:", "discord": "discord:", "whatsapp": "whatsapp:", "settings": "ms-settings:",
    }
    # Actions (and screenshots) are refused while the active window title contains any of these.
    deny_windows: list[str] = ["password", "keepass", "bitwarden", "1password", "lastpass", "wallet",
                               "metamask", "binance", "paypal", "bank", "login", "sign in", "verification"]
    # These always need your explicit yes, even after you pressed 'a' (approve rest of task).
    always_ask_words: list[str] = ["delete", "remove", "send", "submit", "pay", "purchase", "buy",
                                   "transfer", "publish", "post", "confirm", "format", "uninstall",
                                   "sign out", "withdraw", "checkout", "order"]


class ObserveCfg(BaseModel):
    interval_s: int = 45          # seconds between looks at the screen you chose (only while no task is running)
    max_width: int = 1280
    skip_titles: list[str] = ["incognito", "inprivate", "private browsing", "password", "bank", "wallet", "paypal", "keepass", "bitwarden"]


class Config(BaseModel):
    ollama: OllamaCfg = OllamaCfg()
    models: ModelsCfg = ModelsCfg()
    router: RouterCfg = RouterCfg()
    agents: AgentsCfg = AgentsCfg()
    team: TeamCfg = TeamCfg()
    jobs: JobsCfg = JobsCfg()
    translate_english: bool = False    # off = faster. You can still translate any card on demand with its EN button
    fast_lane: FastLaneCfg = FastLaneCfg()
    paths: PathsCfg = PathsCfg()
    voice: VoiceCfg = VoiceCfg()
    video: VideoCfg = VideoCfg()
    shorts: ShortsCfg = ShortsCfg()
    computer: ComputerCfg = ComputerCfg()
    comfyui: ComfyCfg = ComfyCfg()
    mcp: McpCfg = McpCfg()
    observe: ObserveCfg = ObserveCfg()
    browser_port: int = 9333      # DevTools port of the agent browser (localhost only)
    browser_screen: int = 0       # 0 = auto (last shared screen); or force a monitor number for the agent browser
    root: Path = Path(".")

    @property
    def default_model_entry(self):
        return self.models.fast if self.router.prefer_small else self.models.main

    @property
    def default_model(self) -> str:
        """The model used when nothing else is chosen: the small one in the speed profile (so the big one never gets loaded next to it)."""
        return (self.models.fast if self.router.prefer_small else self.models.main).name

    def resolve(self, rel: str | Path) -> Path:
        p = Path(rel)
        return p if p.is_absolute() else self.root / p


def _default_path() -> Path:
    env = os.environ.get("WB_CONFIG")
    if env:
        return Path(env)
    here = Path("config.yaml")
    if here.exists():
        return here
    from . import runtime
    return runtime.app_root() / "config.yaml"


def load_config(path: str | Path | None = None) -> Config:
    p = Path(path) if path else _default_path()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    data = dict(data or {})
    data.pop("root", None)
    cfg = Config(**data)
    cfg.root = p.resolve().parent
    return cfg
