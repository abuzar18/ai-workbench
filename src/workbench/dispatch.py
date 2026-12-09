"""Voice latency: decide in about a second whether a spoken request is just chat or a real task.

- chat / simple question  -> answered right away by the already-loaded model (only when the GPU is idle), no job
- anything else           -> a one-line spoken acknowledgement (no model call, instant) + a full background task
Anything doubtful becomes a task: a wrong 'task' costs a few seconds, a wrong 'chat' answer could be wrong or stale."""
from __future__ import annotations
import json
import random
import re
import httpx
from . import jobs
from .config import Config
from .llm import Ollama
from .voice import lang_name, to_speakable

ACKS = {
    "en": ["On it.", "Working on it.", "Got it, doing that now."],
    "ur": ["ٹھیک ہے، ابھی کرتا ہوں۔", "جی، کام شروع کر دیا۔"],
    "hi": ["ठीक है, अभी करता हूँ।", "जी, काम शुरू कर दिया।"],
    "pa": ["ਠੀਕ ਹੈ, ਹੁਣੇ ਕਰਦਾ ਹਾਂ।"],
    "ar": ["حاضر، أعمل على ذلك الآن."],
    "fa": ["باشه، همین الان انجام می‌دهم."],
    "bn": ["ঠিক আছে, এখনই করছি।"],
    "tr": ["Tamam, hemen yapıyorum."],
    "es": ["Enseguida.", "Me pongo con ello."],
    "fr": ["Je m'en occupe.", "C'est parti."],
    "de": ["Mache ich sofort."],
    "ru": ["Сейчас сделаю."],
    "zh": ["好的，马上处理。"],
}

PROMPT = """You are the instant-reply layer of a voice assistant. Decide how to handle the user's spoken request.
Return JSON only: {"kind": "chat" or "task", "reply": "...", "agent": "..."}
- "chat": greetings, small talk, thanks, or a simple question you can answer fully from general knowledge in 1-3 short spoken sentences.
  Put the answer in "reply", in the user's language, plain speech: no markdown, lists, links or emoji.
- "task": EVERYTHING else: anything needing the web, today's or recent information (prices, news, weather, scores), files, the PC or screen,
  other apps, writing a deliverable, code, images/video/audio, research, or multiple steps. Use "reply": "".
For "task", also set "agent" to the best name from the list below, or "" if none fits.
When unsure, choose "task"."""


ACTION = re.compile(r"\b(change|set|turn|toggle|click|press|tap|type|write|open|close|add|remove|delete|update|edit|post|comment|like|follow|"
                    r"connect|send|scroll|select|fill|submit|enable|disable|switch|hide|show|make|apply|accept|save|rename|move|drag|"
                    r"search|find|go to|navigate|reply|share|upload|download|install)\b", re.I)
DEIXIS = re.compile(r"\b(this|here|my|that|the)\s+(page|post|profile|status|setting|settings|tab|window|screen|button|form|site|"
                    r"account|inbox|email|message|comment|section|skill|skills|name|photo|headline|about)\b|\bon (the|my) screen\b|"
                    r"\b(open to work|linkedin|upwork|chrome|gmail|youtube|excel|word|notepad)\b", re.I)


def looks_like_action(text: str, context: str = "") -> bool:
    """A request to DO something in/with what is on screen. Never treated as chat; goes to the screen operator."""
    return bool(ACTION.search(text)) and bool(context or DEIXIS.search(text))


def ack(lang: str | None) -> str:
    return random.choice(ACKS.get((lang or "en")[:2].lower(), ACKS["en"]))


def _triage_ok(cfg) -> bool:
    """The quick 'is this just chat?' call is fine when nothing is running, or when Ollama is really serving requests side by
    side. If Ollama is serial it would wait behind the running task, so skip it then."""
    if jobs.active_count(cfg) == 0:
        return True
    from . import perf
    seen = perf.observed_parallel(cfg)
    return seen is not None and seen >= 2


def _triage_ran(cfg: Config, text: str) -> bool:
    return cfg.fast_lane.enabled and len(text) <= cfg.fast_lane.max_chars


def triage(cfg: Config, text: str, lang: str | None, context: str = "", model_key: str | None = None) -> tuple[str, str, str]:
    """('chat', reply, '') or ('task', '', agent_name_or_''). Never raises: any trouble means 'task'."""
    fl = cfg.fast_lane
    if not fl.enabled or len(text) > fl.max_chars:
        return "task", "", ""
    try:
        llm = Ollama(cfg, client=httpx.Client(base_url=cfg.ollama.url, timeout=25))
        key = model_key if model_key in ("fast", "main") else fl.model
        name = (cfg.models.fast if key == "fast" else cfg.models.main).name
        if name not in llm.installed():
            return "task", "", ""
        from .agents.spec import AgentStore
        specs = AgentStore(cfg).list_active()
        menu = "\n".join(f"- {a.name}: {a.description[:90]}" for a in specs)
        system = PROMPT + "\nAgents:\n" + menu + (f"\nThe user speaks {lang_name(lang)}." if lang and not lang.startswith("en") else "")
        earlier = jobs.recent_context(cfg, n=3, chars=700)
        if earlier:
            system += f"\nEarlier in this conversation (for follow-ups like 'yes' or 'do that'):\n{earlier}"
        raw = llm.chat(text, system=system, model=name, think=False, json_mode=True)
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
        reply = str(data.get("reply", "")).strip()
        if data.get("kind") == "chat" and reply:
            return "chat", reply, ""
        agent = str(data.get("agent", "")).strip()
        return "task", "", agent if any(a.name == agent for a in specs) else ""
    except Exception:
        pass
    return "task", "", ""


def dispatch(cfg: Config, text: str, *, lang: str | None = None, via_voice: bool = False, context: str = "",
             slow: bool = False, agent: str | None = None, quick: bool = True,
             model: str | None = None, models: list[str] | None = None) -> dict:
    """Returns {"id": job id, "ack": str, "reply": str}. A quick reply is stored as an already-finished job."""
    if quick and not agent and not models:               # instant skills (music, volume, open an app, time): no model, no GPU, ~ms
        from . import skills
        done = skills.run(cfg, text, lang)
        if not done:                                      # no skill yet: build one now (one quick model call), run it, keep it
            from . import skillbook
            done = skillbook.build_and_run(cfg, text, lang)
        if done:
            jid = jobs.submit_done(cfg, text, done, lang=lang, via_voice=via_voice, model="skill (no AI needed)",
                                   spoken=to_speakable(done, cfg.voice.speak_max_chars))
            return {"id": jid, "ack": "", "reply": done}
    from .skills import is_complaint
    if is_complaint(text):                                # the last action did not work: say so, so the agent checks instead of repeating
        context = (context + " " if context else "") + ("The user says the previous action did NOT work. Look at the real state "
                   "(window, screen, file) first, find why, then do it properly with a different method, and verify before you reply.")
    if model == "chat":                                   # light model, plain conversation, no tools/agents/jobs
        from . import chat
        try:
            reply, used = chat.reply(cfg, text, lang, context)
        except Exception as e:
            reply, used = f"Chat model problem: {e}", "chat"
        jid = jobs.submit_done(cfg, text, reply, lang=lang, via_voice=via_voice, model=used,
                               spoken=to_speakable(reply, cfg.voice.speak_max_chars))
        return {"id": jid, "ack": "", "reply": reply}
    if via_voice and not agent and context and looks_like_action(text, context):
        agent, quick = "computer_operator", False
    routed = False
    models = [m for m in (models or []) if m in jobs.MODEL_KEYS]
    if model not in jobs.MODEL_KEYS:
        model = None
    if len(models) == 1:
        model, models = models[0], []
    if quick and via_voice and not agent and not models and model in (None, "fast", "main") and _triage_ok(cfg):
        kind, reply, picked = triage(cfg, text, lang, context, model)
        routed = kind == "task" and _triage_ran(cfg, text)      # the triage call already tried to pick an agent: do not ask the model a second time
        if kind == "task" and picked:                        # the same call also routed the task: skip a second routing call
            from .agents.spec import AgentStore
            from .router import pick_agent
            if not pick_agent(text, AgentStore(cfg).list_active())[1]:      # keyword routing still wins when it matches
                agent = picked
        if kind == "chat":
            key = model if model in ("fast", "main") else cfg.fast_lane.model
            used = (cfg.models.fast if key == "fast" else cfg.models.main).name
            jid = jobs.submit_done(cfg, text, reply, lang=lang, via_voice=True, model=used,
                                   spoken=to_speakable(reply, cfg.voice.speak_max_chars))
            if cfg.translate_english:
                jobs.translate_quick(cfg, jid, text, reply, lang)
            return {"id": jid, "ack": "", "reply": reply}
    jid = jobs.submit(cfg, text, agent=agent, model=model, models=models or None, slow=slow, lang=lang,
                      via_voice=via_voice, context=context, routed=routed)
    return {"id": jid, "ack": ack(lang) if via_voice else "", "reply": ""}
