"""Skills the assistant BUILDS ITSELF, so a PC command it once worked out runs instantly next time, with no tool loop.

Why: the agent loop (look, think, click, check) is slow and sometimes fails on simple commands ("next gaana lagao"). Instead,
for a short command with no skill yet, the model writes a small PLAN from a fixed set of fast, deterministic ACTIONS (media keys,
open app/URI in the background, a key into a window, wait...). The plan runs immediately; if every step works it is saved in
data/memory/skills.json with trigger phrases in English, Roman Hinglish/Urdu, Hindi and Urdu script, and from then on it runs in
milliseconds without the model. A task that FAILED also gets a skill designed in the background (tried next time). A skill that
fails 3 times is dropped. Agents can save one on purpose (`save_skill`), list and forget them.

Plans are data, not code: only the ACTIONS below can run, each through the normal tools (Permissions panel still applies)."""
from __future__ import annotations
import difflib
import json
import os
import re
import time
from pathlib import Path
from .config import Config

ACTIONS = {
    "media_key": "media_key(action, times=1): play_pause, next, previous, stop, volume_up, volume_down, mute. Works for Spotify/YouTube in any "
                 "app. One volume press = 2%: 'thoda' = times 5, 'zyada/bahut' = 15, 'full/max' = 50, 'half' = set by 25.",
    "open_app": "open_app(name): open an installed app in the background (spotify, notepad, chrome, discord, calculator, settings...).",
    "open_uri": "open_uri(uri): open an app link in the background. Spotify: spotify:collection:tracks (Liked Songs page). Windows settings "
                "(pick the one that MATCHES the request): ms-settings:network-wifi (wifi), ms-settings:bluetooth, ms-settings:display "
                "(screen/brightness), ms-settings:sound, ms-settings:nightlight, ms-settings:batterysaver (battery), ms-settings:windowsupdate, "
                "ms-settings:apps, ms-settings:privacy-microphone, ms-settings:privacy-webcam, ms-settings:personalization-background (wallpaper), "
                "ms-settings:network-airplanemode, ms-settings:printers, ms-settings:mousetouchpad, ms-settings:dateandtime.",
    "open_url": "open_url(url): open a https web page in the default browser.",
    "win_key": "win_key(window, key): press a key in a window WITHOUT focus: enter, space, tab, escape, up, down, ctrl+l...",
    "win_type": "win_type(window, text): type text into a window without focus.",
    "spotify_liked": "spotify_liked(): start the user's Liked Songs on Spotify and check it plays.",
    "wait": "wait(seconds): pause 0.2-5 s between steps (apps need a moment to open).",
}

BUILD_PROMPT = """You turn a short spoken PC command into a reusable SKILL: a plan of fast actions. The user speaks English, Roman
Hinglish/Urdu, Hindi or Urdu. Available actions (use ONLY these, exact names and argument names):
{actions}
Return JSON only:
{{"can": true, "name": "short_snake_case", "reply": "one short confirmation in the user's language and style",
  "phrases": ["8-12 ways people say this: English, Roman Hinglish/Urdu, Hindi in Devanagari, Urdu in Urdu script"],
  "steps": [{{"action": "...", "args": {{...}}}}]}}
or {{"can": false}} when the command needs reading the screen, CHOOSING content by name (a specific song, artist, album or playlist:
the search result must be clicked, which these actions cannot do), typing a long text, the web, files, or more than 6 steps.
The reply must say only what the steps really do.
Prefer media keys and URIs (no window needed). Never invent an action."""

STORE_NAME = "skills.json"
MAX_FAILS = 3
COMMAND_WORDS = re.compile(
    r"\b(play|pause|stop|skip|next|previous|open|close|start|launch|turn|mute|unmute|volume|lagao|laga|chalao|chala|bajao|band|kholo|"
    r"khol|roko|badhao|badlo|change|kam|karo|kar|do|on|off|switch|bluetooth|wifi|brightness|playlist|spotify|youtube|track|song|gaana|gana)\b"
    r"|लगाओ|चलाओ|खोलो|बंद|रोको|करो|बढ़ाओ|کرو|لگاؤ|چلاؤ|کھولو|بند|روکو|بڑھاؤ", re.I)


def _path(cfg: Config) -> Path:
    return cfg.resolve(cfg.paths.memory) / STORE_NAME


def load(cfg: Config) -> list[dict]:
    p = _path(cfg)
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("skills", [])
    except (OSError, json.JSONDecodeError):
        return []


def _save_all(cfg: Config, skills: list[dict]) -> None:
    p = _path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"skills": skills}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _mutate(cfg: Config, fn) -> list[dict]:
    from . import locks
    with locks.file_lock(_path(cfg).with_suffix(".lock")):
        skills = load(cfg)
        fn(skills)
        _save_all(cfg, skills)
    return skills


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[.!?,،۔।'\"]", " ", (text or "").lower())).strip()


def looks_like_command(text: str) -> bool:
    """Short and imperative: worth one quick model call to build a skill. Questions, chat and long tasks are not."""
    t = norm(text)
    from .tools.base import SETUP_WORDS
    if SETUP_WORDS.search(t):                      # "github connect kar do": the agent's connector_add, not a media-key plan
        return False
    from .skills import is_complaint
    if is_complaint(t):                            # 'nai hoa play' became a saved skill that replied 'Waise bhi chalti hai?' (real)
        return False
    return 0 < len(t) <= 60 and len(t.split()) <= 8 and bool(COMMAND_WORDS.search(t)) and not t.endswith("?")


def valid_steps(steps) -> list[dict]:
    """Keep only known actions with sane arguments; anything else makes the plan invalid (empty list)."""
    out = []
    if not isinstance(steps, list) or not 0 < len(steps) <= 6:
        return []
    for st in steps:
        if not isinstance(st, dict) or st.get("action") not in ACTIONS:
            return []
        args = st.get("args") or {}
        if not isinstance(args, dict):
            return []
        if st["action"] == "open_uri" and str(args.get("uri", "")).lower().startswith("spotify:search"):
            return []                                  # a search page does not play anything: that needs the agent to click
        out.append({"action": st["action"], "args": {k: v for k, v in args.items() if isinstance(v, (str, int, float, bool))}})
    return out


def match(cfg: Config, text: str, cutoff: float = 0.86) -> dict | None:
    t = norm(text)
    if not t:
        return None
    best, score = None, 0.0
    for sk in load(cfg):
        for ph in sk.get("phrases", []):
            r = 1.0 if norm(ph) == t else difflib.SequenceMatcher(None, norm(ph), t).ratio()
            if r > score:
                best, score = sk, r
    return best if score >= cutoff else None


# ------------------------------------------------------------------ running a plan
def _ctx(cfg: Config):
    from .tools.base import Ctx
    return Ctx(cfg, None)


def run_steps(cfg: Config, steps: list[dict]) -> list[str]:
    """Runs every step; raises on the first failure (so a bad plan is never saved as working)."""
    from .tools import REGISTRY
    from . import skills as sk
    out = []
    for st in valid_steps(steps):
        a, args = st["action"], st["args"]
        if a == "wait":
            time.sleep(max(0.2, min(float(args.get("seconds", 1)), 5)))
            out.append("waited")
        elif a == "open_uri":
            uri = str(args.get("uri", ""))
            if not re.match(r"^(spotify|ms-settings|ms-|mailto|steam|discord|zoommtg|whatsapp|tel):", uri, re.I):
                raise ValueError(f"not an app link: {uri}")
            sk._start_uri(uri)
            out.append(f"opened {uri}")
        elif a == "spotify_liked":
            out.append(sk._liked(cfg))
        elif a == "open_app":
            out.append(REGISTRY["open_app"].fn(_ctx(cfg), str(args.get("name", "")), True))
        else:
            r = REGISTRY[a].fn(_ctx(cfg), **args)
            if isinstance(r, str) and r.startswith("ERROR"):
                raise RuntimeError(r)
            out.append(r)
    return out


def run_learned(cfg: Config, text: str, lang: str | None = None) -> str | None:
    sk = match(cfg, text)
    if not sk:
        return None
    from . import access
    if not access.perm(cfg, "control"):
        return None
    try:
        run_steps(cfg, sk["steps"])
    except Exception as e:
        record(cfg, sk["name"], ok=False, error=f"{type(e).__name__}: {e}")
        return None
    record(cfg, sk["name"], ok=True)
    return sk.get("reply") or "Done."


def record(cfg: Config, name: str, ok: bool, error: str = "") -> None:
    def fn(skills: list[dict]) -> None:
        for s in list(skills):
            if s["name"] == name:
                if ok:
                    s["uses"], s["fails"] = s.get("uses", 0) + 1, 0
                else:
                    s["fails"], s["last_error"] = s.get("fails", 0) + 1, error[:200]
                    if s["fails"] >= MAX_FAILS:
                        skills.remove(s)
    _mutate(cfg, fn)


def save_skill(cfg: Config, name: str, phrases: list[str], steps: list[dict], reply: str = "", source: str = "",
               tested: bool = True) -> dict:
    steps = valid_steps(steps)
    phrases = [p.strip() for p in (phrases or []) if isinstance(p, str) and p.strip()][:16]
    if not steps or not phrases:
        raise ValueError("a skill needs 1-6 valid steps and at least one phrase")
    name = re.sub(r"[^a-z0-9_]+", "_", (name or "skill").lower()).strip("_")[:40] or "skill"
    new = {"name": name, "phrases": phrases, "steps": steps, "reply": reply[:200], "source": source[:200], "tested": tested,
           "created": time.time(), "uses": 0, "fails": 0}

    def fn(skills: list[dict]) -> None:
        for s in list(skills):
            if s["name"] == name:
                new["phrases"] = list(dict.fromkeys(s.get("phrases", []) + new["phrases"]))[:24]
                skills.remove(s)
        skills.append(new)
    _mutate(cfg, fn)
    return new


def forget(cfg: Config, name: str) -> bool:
    gone = []
    _mutate(cfg, lambda skills: [skills.remove(s) or gone.append(s) for s in list(skills) if s["name"] == name])
    return bool(gone)


# ------------------------------------------------------------------ building a new skill with the model
def design(cfg: Config, llm, text: str) -> dict | None:
    actions = "\n".join(f"- {v}" for v in ACTIONS.values())
    from .llm import chat_json, obj, arr, STR, BOOL
    schema = obj({"can": BOOL, "name": STR, "reply": STR, "phrases": arr(STR),
                  "steps": arr(obj({"action": {"type": "string", "enum": list(ACTIONS)}, "args": {"type": "object"}}))},
                 ["can"])                                     # the model can only pick real actions (enum)
    plan = chat_json(llm, text, system=BUILD_PROMPT.format(actions=actions), schema=schema)
    if not plan.get("can"):
        return None
    steps = valid_steps(plan.get("steps"))
    if not steps:
        return None
    plan["steps"] = steps
    plan["phrases"] = list(dict.fromkeys([text] + [p for p in plan.get("phrases", []) if isinstance(p, str)]))
    return plan


def _llm(cfg: Config):
    import httpx
    from .llm import Ollama
    return Ollama(cfg, client=httpx.Client(base_url=cfg.ollama.url, timeout=25))


def build_and_run(cfg: Config, text: str, lang: str | None = None, llm=None) -> str | None:
    """No skill yet: ask the model for a plan (one quick call), run it now, save it if it worked. None -> normal task."""
    if not looks_like_command(text):
        return None
    from . import access
    if not access.perm(cfg, "control"):
        return None
    try:
        plan = design(cfg, llm or _llm(cfg), text)
        if not plan:
            return None
        run_steps(cfg, plan["steps"])
    except Exception:
        return None
    save_skill(cfg, plan.get("name", ""), plan["phrases"], plan["steps"], plan.get("reply", ""), source=text)
    return plan.get("reply") or "Done."


def learn_from_failure(cfg: Config, text: str, llm=None) -> dict | None:
    """A task failed: design a skill for it in the background (not run now). It is tried the next time the user says it,
    and dropped after 3 failures."""
    if not looks_like_command(text) or match(cfg, text):
        return None
    try:
        plan = design(cfg, llm or _llm(cfg), text)
    except Exception:
        return None
    if not plan:
        return None
    return save_skill(cfg, plan.get("name", ""), plan["phrases"], plan["steps"], plan.get("reply", ""), source=text, tested=False)
