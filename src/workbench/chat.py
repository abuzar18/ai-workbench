"""Chat mode: a light model, plain conversation, no tools or agents. Fast and hard to break.

The conversation history is the shared job store (prefs.chat_since marks 'New chat'), so the overlay and the web page are one thread. For doing things on the PC, switch back to Auto."""
from __future__ import annotations
import httpx
from .config import Config
from .llm import Ollama
from .voice import lang_name

SYSTEM = ("You are a friendly, sharp voice assistant having a casual conversation. Answer in 1-4 short spoken sentences: no markdown, "
          "lists, links or emoji. Reply in the same language the user used. If they ask you to DO something on the PC, browse, "
          "open files or search the web, say in one short sentence that they should switch the model button to Auto for that.")


def reset(cfg: Config | None = None) -> None:
    """Start a fresh conversation. Shared: the overlay and the web page both see it."""
    from . import prefs
    if cfg is not None:
        prefs.save(cfg, new_chat=True)


def model_name(cfg: Config, installed: set[str], busy: bool = False) -> str:
    # while tasks are running, chat on the model they already use: loading a different one would evict it mid-task
    for e in ((cfg.default_model_entry, cfg.models.chat) if busy else (cfg.models.chat, cfg.models.fast, cfg.models.main)):
        if e.name in installed:
            return e.name
    raise RuntimeError(f"No chat model installed. Run: ollama pull {cfg.models.chat.name}")


def reply(cfg: Config, text: str, lang: str | None = None, context: str = "") -> tuple[str, str]:
    """Returns (answer, model name). Raises RuntimeError with a readable message if Ollama/model is unavailable."""
    llm = Ollama(cfg, client=httpx.Client(base_url=cfg.ollama.url, timeout=90))
    from . import jobs
    name = model_name(cfg, llm.installed(), busy=jobs.active_count(cfg) > 0)
    system = SYSTEM + (f" The user speaks {lang_name(lang)}." if lang and not lang.startswith("en") else "")
    if context:
        system += f" (The user is currently looking at: {context[:200]})"
    from . import prefs
    turns = jobs.recent_turns(cfg, n=6, since=prefs.load(cfg)["chat_since"])          # shared with the overlay/web page and with task answers
    msgs = [{"role": "system", "content": system}]
    for q, a in turns:
        msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    msgs.append({"role": "user", "content": text})
    m = llm.message(msgs, model=name, think=False)
    out = (m.get("content") or "").strip() or "Sorry, I didn't catch that."
    return out, name
