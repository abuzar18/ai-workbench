"""Speech to text with Gemini when it is connected (more accurate than local Whisper for mixed Urdu/Hindi/English; real: local
Whisper turned short Urdu into Danish). Same result shape as voice.transcribe_full, so the mic, captions and dubbing use it as is.

voice.stt: 'auto' (Gemini when a Gemini key is saved, else local), 'cloud' (Gemini only, error if it fails), 'local' (Whisper only).
The audio is compressed to 16 kHz mono Opus (32 kbps: ~75 minutes fit in Gemini's 20 MB inline limit) and sent inline; nothing
is stored on Google's side."""
from __future__ import annotations
import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path
import httpx
from .config import Config

API = "https://generativelanguage.googleapis.com/v1beta"
MAX_INLINE = 19_000_000

PROMPT = """Transcribe this audio EXACTLY as spoken. Do not translate, do not summarise, do not fix grammar, do not add words.
Write each language in its normal script: Urdu in Urdu script, Hindi in Devanagari, English in Latin letters, Punjabi in its
usual script; keep code-switching (mixed sentences) exactly as spoken. Gaming/tech words stay as said (clutch, ace, Vandal).
If a part is unclear, write your best guess followed by (?). If there is no speech, return no segments.
Return ONLY JSON: {"language": "<main ISO code: ur, hi, en, pa, ar...>", "segments": [{"start": 0.0, "end": 0.0, "text": "..."}]}
with start/end in seconds from the start of the audio, one segment per sentence or phrase."""


def _gemini(cfg: Config) -> tuple[str, list[str]] | None:
    from . import cloud
    s = cloud.settings(cfg)
    if s["provider"] != "gemini" or not s["key"] or not s["enabled"]:
        return None
    first = s["model"] if s["model"] not in ("gemini-flash-lite-latest",) else "gemini-flash-latest"
    return s["key"], list(dict.fromkeys([first, "gemini-flash-latest", "gemini-flash-lite-latest"]))


def _opus(path: Path) -> bytes:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "a.ogg"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus",
                            "-b:a", "32k", str(out)], capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            raise RuntimeError("audio convert failed: " + r.stderr[-200:])
        return out.read_bytes()


def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    d = json.loads(m.group(0)) if m else {}
    segs = []
    for s in d.get("segments") or []:
        t = str(s.get("text", "")).strip()
        if not t:
            continue
        try:
            a, b = float(s.get("start", 0)), float(s.get("end", 0))
        except (TypeError, ValueError):
            a, b = 0.0, 0.0
        segs.append({"start": a, "end": max(b, a + 0.3), "text": t, "unclear": t.endswith("(?)")})
    return {"language": str(d.get("language") or "")[:5].lower(), "segments": segs}


def transcribe(cfg: Config, path: str | Path, language: str | None = None, keep_unclear: bool = False,
               client: httpx.Client | None = None) -> dict | None:
    """None = no Gemini key (use local Whisper). Raises when Gemini fails, so the caller can fall back."""
    g = _gemini(cfg)
    if not g:
        return None
    key, models = g
    audio = _opus(Path(path))
    if len(audio) > MAX_INLINE:
        return None                                        # very long audio: local Whisper (keeps working offline too)
    prompt = PROMPT + (f"\nThe speaker uses language code '{language}'." if language else "")
    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "audio/ogg", "data": base64.b64encode(audio).decode()}}, {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0}}
    http = client or httpx.Client(timeout=120)
    last = ""
    for m in models:
        try:
            r = http.post(f"{API}/models/{m}:generateContent", headers={"x-goog-api-key": key}, json=body)
        except httpx.TimeoutException:
            last = f"{m}: timeout"
            continue
        if r.status_code in (429, 500, 503, 404):
            last = f"{m}: {r.status_code}"
            continue
        r.raise_for_status()
        parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
        d = parse("".join(p.get("text", "") for p in parts if not p.get("thought")))
        segs = d["segments"] if keep_unclear else [s for s in d["segments"] if not s["unclear"]]
        text = " ".join(s["text"].removesuffix("(?)").strip() if not keep_unclear else s["text"] for s in segs).strip()
        return {"text": text, "segments": segs, "language": language or d["language"] or "", "probability": 1.0 if text else 0.0,
                "engine": f"gemini/{m}"}
    raise RuntimeError("Gemini transcription failed: " + last)
