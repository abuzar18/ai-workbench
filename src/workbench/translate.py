"""English side-translation of what you said and what the bot answered, for non-English conversations.
Runs after the task (GPU already free), best effort: failures just mean no translation is shown."""
from __future__ import annotations
import json
import re
import httpx
from .config import Config
from .llm import Ollama


def needs_translation(text: str, lang: str | None = None) -> bool:
    if lang:
        return not lang.lower().startswith("en")
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(ord(c) > 127 for c in letters) / len(letters) > 0.3


def to_english(cfg: Config, task: str = "", answer: str = "", lang: str | None = None) -> dict:
    """Returns {"task_en": ..., "answer_en": ...} (only keys that needed translating and succeeded)."""
    todo = {k: v for k, v in (("task", task), ("answer", answer)) if v.strip() and needs_translation(v, lang)}
    if not todo:
        return {}
    try:
        llm = Ollama(cfg, client=httpx.Client(base_url=cfg.ollama.url, timeout=60))
        system = ("Translate each value of the JSON object into natural English. Keep names, numbers and code as they are. "
                  "Return JSON with the same keys and only the translations.")
        raw = llm.chat(json.dumps({k: v[:3000] for k, v in todo.items()}, ensure_ascii=False), system=system,
                       model=cfg.default_model, think=False, json_mode=True)
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group(0)) if m else {}
        return {f"{k}_en": str(data[k]).strip() for k in todo if str(data.get(k, "")).strip()}
    except Exception:
        return {}
