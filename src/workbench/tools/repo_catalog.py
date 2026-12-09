"""repo_catalog: the open-source projects the user collected (cinematic video, avatars, agents, skills, connectors), with what each
does, whether it fits this PC (RTX 3070, 8 GB VRAM) and HOW it is used here. The assistant checks it before saying something is
impossible, and to pick the right engine (e.g. real motion -> Wan 2.2; a talking photo -> LivePortrait).

status: built-in (works now) | setup (one command) | planned (next to integrate) | skills (import with skillpack_import) | connector (connector_add / MCP) |
        idea (adopted as a design in this app) | cloud-gpu (needs > 8 GB VRAM: rent a GPU or a paid API)"""
from __future__ import annotations
import re
from .base import register, Ctx

REPOS = [
    # ---- cinematic video / motion
    ("Wan 2.2", "https://github.com/Wan-Video/Wan2.2", "video", "text/image-to-video with real motion; Wan2.2-Animate for characters",
     "8GB with offload (TI2V 5B)", "setup", "make_story motion (videogen.wan_clip) after `wb setup --wan` (18 GB)"),
    ("fal.ai (Seedance, Kling, Veo, Wan hosted)", "https://fal.ai", "video", "hosted image-to-video, real action, 5-15 s clips, one key",
     "cloud", "built-in", "make_story motion first choice after `wb video set KEY` / Connect tab (pay per second)"),
    ("ComfyUI", "https://github.com/comfyanonymous/ComfyUI", "video", "node engine for image/video models", "yes", "built-in",
     "generate_image, Wan 2.2 clips; auto-started"),
    ("Gemini Omni Flash", "https://aistudio.google.com/docs/omni", "video", "image-to-video 3-15 s with audio, 6 character references",
     "cloud", "built-in", "make_story motion (videogen.omni_clip); needs a PAID Gemini tier (free = 0/day)"),
    ("Wan 2.2 Animate Replace / MiniMax Recast", "https://fal.ai/models/fal-ai/wan/v2.2-14b/animate/replace", "avatar",
     "replace the person in a video with another (the user), keep motion, scene light, camera and sound", "cloud (14B)", "built-in",
     "replace_reactor (hosted with a fal key; local head swap without one)"),
    ("MotionCanvas", "https://github.com/Doubiiu/MotionCanvas", "video", "camera + object motion control from one image",
     "no (research code, >8GB)", "idea", "camera moves per shot in cinema.py / motion prompts"),
    ("Motion Mirror", "https://github.com/halli75/motion-mirror", "video", "your character performs a reference video's movement",
     "no (9 GB minimum)", "cloud-gpu", "rent a GPU; or Gemini Omni with a reference video"),
    ("Open Genjutsu", "https://github.com/wolfwdavid/open-genjutsu", "video", "replace the person in a video, keep performance/camera",
     "no", "cloud-gpu", "rent a GPU"),
    ("LivePortrait", "https://github.com/KwaiVGI/LivePortrait", "avatar", "animate a still face from a driving video (expressions, head)",
     "yes (~4 GB)", "planned", "next: a ComfyUI node for the reacting/talking avatar"),
    ("MuseTalk", "https://github.com/TMElyralab/MuseTalk", "avatar", "audio-driven lip sync (talking head)", "yes (~6 GB)", "planned",
     "planned: lip-synced commentary avatar"),
    ("EchoMimic", "https://github.com/antgroup/echomimic", "avatar", "audio-driven portrait animation", "borderline", "cloud-gpu", "-"),
    ("Vidify", "https://github.com/devasan1/vidify", "video", "local studio UI over 34 video models", "depends", "idea",
     "this app's tools cover its main flows"),
    ("Nosi", "https://github.com/ZoreAnuj/nosi", "avatar", "LivePortrait + EchoMimic + MuseTalk + composition", "depends", "idea", "-"),
    ("OpenMotion", "https://github.com/nexu-io/openmotion", "video", "reference video -> editable motion graphics", "yes", "idea", "-"),
    # ---- assistants / agent platforms
    ("OpenAgent", "https://github.com/muhtalhakhan/open-agent", "agent", "browser/computer use, MCP, memory, planning", "yes", "idea",
     "same pieces exist here: agent browser, win_* tools, MCP connectors, playbooks"),
    ("OpenClaw", "https://github.com/openclaw/openclaw", "agent", "always-on personal agent, messaging, skills", "yes", "idea",
     "overlay mic + jobs + skillbook"),
    ("Hermes Agent", "https://github.com/NousResearch/hermes-agent", "agent", "self-improving, evolving skills, memory, schedules",
     "yes", "idea", "skillbook (self-built skills), playbooks (learn before), skillpack_create"),
    ("Nanobot", "https://github.com/HKUDS/nanobot", "agent", "light Python agent: MCP, memory, delegation", "yes", "idea",
     "team mode (orchestrator.py)"),
    ("OpenHands", "https://github.com/All-Hands-AI/OpenHands", "agent", "coding agent with terminal/repo/browser", "yes", "idea",
     "run_python + coder agent"),
    ("Open WebUI", "https://github.com/open-webui/open-webui", "agent", "chat UI for Ollama + tools + RAG", "yes", "idea",
     "this app's portal (chats, Connect, Knowledge)"),
    ("LangGraph", "https://github.com/langchain-ai/langgraph", "framework", "stateful agent graphs, checkpoints", "yes", "idea",
     "jobs + team orchestrator (files as state)"),
    ("PydanticAI", "https://github.com/pydantic/pydantic-ai", "framework", "typed tools, structured output", "yes", "idea",
     "chat_json with JSON schemas"),
    ("Letta", "https://github.com/letta-ai/letta", "framework", "long-term agent memory", "yes", "idea", "kb + playbooks + sessions"),
    ("CrewAI", "https://github.com/crewAIInc/crewAI", "framework", "multi-agent crews", "yes", "idea", "team mode"),
    ("AutoGen", "https://github.com/microsoft/autogen", "framework", "multi-agent conversation", "yes", "idea", "team mode"),
    ("Open Interpreter", "https://github.com/OpenInterpreter/open-interpreter", "framework", "local code execution", "yes", "idea",
     "run_python"),
    # ---- skills / connectors / automation
    ("Awesome MCP Skills", "https://github.com/alainchen/awesome-mcp-skills", "skills", "catalog of MCP servers + SKILL.md packs",
     "yes", "skills", "skillpack_import(<a listed repo>) / connector_add"),
    ("Awesome Agent Skills", "https://github.com/philipbankier/awesome-agent-skills", "skills", "reusable skill collections", "yes",
     "skills", "skillpack_import(<a listed repo>)"),
    ("Composio", "https://github.com/ComposioHQ/composio", "connector", "hundreds of app integrations with OAuth", "yes", "connector",
     "connector_add(url=<their MCP URL>) with the user's key"),
    ("n8n", "https://github.com/n8n-io/n8n", "connector", "visual automations, webhooks, schedules", "yes", "connector",
     "run n8n, then connector_add its MCP URL"),
    ("Browser Use", "https://github.com/browser-use/browser-use", "connector", "agent drives websites", "yes", "built-in",
     "agent browser (browser_* tools) + playwright connector preset"),
    ("Awesome Computer Use", "https://github.com/hqhq1025/awesome-computer-use-ecosystem", "skills", "desktop/browser automation list",
     "yes", "idea", "win_* background tools, vision_ui"),
    ("Awesome Agent Frameworks", "https://github.com/alexbevi/awesome-agent-frameworks", "skills", "catalog", "yes", "idea", "-"),
    ("Awesome Self-hosted AI", "https://github.com/glincker/awesome-selfhosted-ai", "skills", "catalog", "yes", "idea", "-"),
    ("Awesome Personal Agents", "https://github.com/ahmadyan/awesome-personal-agents", "skills", "catalog", "yes", "idea", "-"),
    ("Awesome MCP Connectors", "https://github.com/Wellux/awesome-mcp-connectors", "connector", "catalog of MCP connectors", "yes",
     "connector", "connector_add"),
]


def find(goal: str = "", kind: str = "") -> list[tuple]:
    words = [w for w in re.findall(r"[a-z0-9]{3,}", (goal or "").lower())]
    out = []
    for r in REPOS:
        if kind and r[2] != kind:
            continue
        text = " ".join(r).lower()
        score = sum(w in text for w in words)
        if not words or score:
            out.append((score, r))
    return [r for _, r in sorted(out, key=lambda x: -x[0])]


@register("repo_catalog", "The open-source projects the user collected (cinematic video, motion, avatars, agents, skills, connectors): what "
          "each does, whether it fits this 8 GB GPU, and how to use it HERE (built-in tool, one setup command, skill import, connector, "
          "or cloud GPU). Check it before saying something cannot be done. goal: what you want (e.g. 'real motion', 'talking photo'). "
          "kind: video|avatar|agent|framework|skills|connector.",
          {"goal": {"type": "string"}, "kind": {"type": "string"}}, ())
def repo_catalog(ctx: Ctx, goal: str = "", kind: str = "") -> str:
    rows = find(goal, kind)[:12]
    if not rows:
        return "nothing matches; kinds: video, avatar, agent, framework, skills, connector"
    return "\n".join(f"- {n} [{status}] {does}. 8 GB: {fits}. Here: {how}. {url}" for n, url, _, does, fits, status, how in rows)
