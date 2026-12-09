"""Make text read like a person wrote it: deterministic lint + constrained rewrite.

This improves natural phrasing. It does NOT hide that text was AI-assisted from detectors,
and it never adds facts: a rewrite that changes numbers or links is discarded.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from pathlib import Path
from .config import Config

BANNED = [
    "delve", "tapestry", "testament to", "ever-evolving", "fast-paced world", "in today's",
    "game-changer", "game changer", "unlock the", "unleash", "leverage", "seamless", "elevate your",
    "navigate the", "realm of", "robust", "cutting-edge", "holistic", "synergy", "paradigm",
    "it's important to note", "it is important to note", "in conclusion", "i hope this helps",
    "great question", "certainly!", "absolutely!", "dive into", "dive deep", "journey",
    "furthermore", "moreover", "in the world of", "take it to the next level",
]
OPENERS = re.compile(r"^\s*(certainly|absolutely|sure thing|of course|great question)\b", re.I)
CONTRAST = re.compile(r"\b(it'?s|this is|that'?s) not (just )?[^.\n]{3,60}[,;.] ?(it'?s|this is|that'?s|but)\b", re.I)
NOT_ONLY = re.compile(r"\bnot only\b[^.\n]{3,80}\bbut (also )?", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")

DEFAULT_STYLE = """Write like a sharp colleague talking, not a brochure.
Short, plain sentences mixed with a few longer ones. Specific details over adjectives.
Contractions are fine. No filler openers, no summary-of-what-I-just-said endings.
No em dashes. At most one exclamation mark. Emojis only if the user's samples use them.
State opinions directly. Never invent facts, numbers, names, clients or results."""


@dataclass
class Issue:
    kind: str
    detail: str


def style_guide(cfg: Config) -> str:
    p = cfg.resolve("prompts/voice.md")
    extra = p.read_text(encoding="utf-8").strip() if p.exists() else ""
    try:
        from . import observer
        learned = observer.style_examples(cfg)
    except Exception:
        learned = ""
    return DEFAULT_STYLE + (f"\n\nThe user's own voice (match it):\n{extra[:2000]}" if extra else "") + learned


def lint(text: str) -> list[Issue]:
    issues: list[Issue] = []
    low = text.lower()
    for ch in ("\u2014", "\u2013"):
        if ch in text:
            issues.append(Issue("dash", f"{text.count(ch)}x '{ch}'"))
    for w in BANNED:
        if w in low:
            issues.append(Issue("phrase", w))
    if OPENERS.search(text):
        issues.append(Issue("opener", "stock opener"))
    for m in CONTRAST.finditer(text):
        issues.append(Issue("contrast", m.group(0)[:70]))
    for m in NOT_ONLY.finditer(text):
        issues.append(Issue("contrast", m.group(0)[:70]))
    if text.count("!") > 1:
        issues.append(Issue("exclaim", f"{text.count('!')} exclamation marks"))
    if len(EMOJI.findall(text)) > 2:
        issues.append(Issue("emoji", "more than 2 emojis"))
    return issues


def _facts(text: str) -> set[str]:
    nums = set(re.findall(r"\d[\d,.%]*", text))
    urls = set(re.findall(r"https?://\S+", text))
    return nums | urls


def _fix_dashes(text: str) -> str:
    return re.sub(r"\s*[\u2014\u2013]\s*", ", ", text)


def polish(llm, cfg: Config, text: str, *, model: str | None = None, rounds: int = 2) -> tuple[str, list[Issue]]:
    """Return (text, remaining_issues). Safe: reverts any rewrite that changes numbers/links."""
    current = text
    for _ in range(rounds):
        issues = lint(current)
        if not issues:
            break
        listing = "\n".join(f"- {i.kind}: {i.detail}" for i in issues)
        prompt = (f"Rewrite the TEXT to fix ONLY these problems:\n{listing}\n\n"
                  "Keep every fact, number, name and link exactly. Do not add claims. "
                  "Keep about the same length and structure. Return only the rewritten text.\n\n"
                  f"TEXT:\n{current}")
        try:
            new = llm.chat(prompt, system=style_guide(cfg), model=model).strip()
        except Exception:
            break
        if new and _facts(new) == _facts(current):
            current = new
        else:
            break
    current = _fix_dashes(current)
    return current, lint(current)
