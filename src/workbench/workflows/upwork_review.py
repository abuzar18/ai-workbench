"""Upwork profile review: screenshots -> extracted text -> rubric score -> rewrite."""
from __future__ import annotations
from pathlib import Path
from ..llm import Ollama

RUBRIC = """Score 1-10 with one-line reasons: title clarity, overview hook (first 2 lines),
specific outcomes/proof, skills relevance, rate positioning, portfolio/credibility.
Then list the 3 highest-impact fixes."""


def review(llm: Ollama, screenshots: list[Path]) -> dict:
    extracted = llm.vision(
        "Transcribe ALL text from this Upwork profile screenshot exactly. "
        "Keep section order. Do not summarize or invent anything.", screenshots)
    scored = llm.chat(f"PROFILE TEXT:\n{extracted}\n\n{RUBRIC}",
                      system="You are a blunt freelance-profile reviewer. Only use the text given.",
                      think=True)
    rewrite = llm.chat(f"PROFILE TEXT:\n{extracted}\n\nREVIEW:\n{scored}\n\n"
                       "Rewrite the title and overview. Do not add claims, clients or results "
                       "that are not in the profile text; mark gaps as [ADD: ...].")
    return {"extracted": extracted, "review": scored, "rewrite": rewrite}
