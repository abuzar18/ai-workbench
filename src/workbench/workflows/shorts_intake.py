"""Intake gate for the Shorts editor. Refuses to run without a permission basis."""
from __future__ import annotations
from dataclasses import dataclass
from ..config import Config


@dataclass
class Intake:
    clip_path: str
    license_basis: str          # e.g. "I own it", "CC license: ...", "written permission from ..."
    niche: str
    language: str = "Urdu/Hinglish"
    duration_s: int = 45
    angle: str | None = None


def validate(i: Intake, cfg: Config) -> None:
    if cfg.shorts.require_license_basis and len(i.license_basis.strip()) < 5:
        raise ValueError("Permission/license basis is required before any clip is processed.")
    if not 35 <= i.duration_s <= 55:
        raise ValueError("Target duration must be 35-55 seconds.")


def source_ratio_ok(source_audio_s: float, narration_s: float, cfg: Config) -> bool:
    """Transformative check: source audio must stay a minority of the runtime."""
    total = source_audio_s + narration_s
    return total > 0 and source_audio_s / total <= cfg.shorts.max_source_audio_ratio
