"""LinkedIn drafts. Human-approve step: this only writes drafts, it never posts."""
from __future__ import annotations
from ..llm import Ollama


def drafts(llm: Ollama, notes: str, n: int = 3) -> str:
    return llm.chat(
        f"Raw notes:\n{notes}\n\nWrite {n} distinct LinkedIn post drafts (hook line, short body, "
        "one closing question). Use only facts in the notes; mark gaps as [ADD: ...].",
        system="Direct, specific, no buzzwords, no fabricated numbers.")
