"""Images for stories, avatars and thumbnails, best source first:
1. Gemini image models (when the key's quota allows; can take REFERENCE images = the character sheets, so faces stay the same)
2. Pollinations (free Flux, no key: 1 image per ~45 s per IP; unlimited with a free 'pollen' key in POLLINATIONS_API_KEY or
   data/memory/cloud.json 'pollinations_key'); the same seed per character keeps them similar
3. (the caller) local ComfyUI, then a designed title card.
Each returns the written path or None, never raises for 'not available'."""
from __future__ import annotations
import base64
import os
import re
import time
import urllib.parse
from pathlib import Path
import httpx
from .config import Config

API = "https://generativelanguage.googleapis.com/v1beta"
MODELS = ("gemini-3.1-flash-image", "gemini-nano-banana-2.1", "gemini-3.1-flash-image-preview", "gemini-2.5-flash-image")
POLL = "https://image.pollinations.ai/prompt/"
_GEMINI_IMG_OFF_UNTIL = 0.0          # quota 429: do not ask again for a while (every scene would wait for nothing)


def gemini_image(cfg: Config, prompt: str, out: Path, aspect: str = "9:16", refs: list[Path] | None = None,
                 client: httpx.Client | None = None) -> Path | None:
    global _GEMINI_IMG_OFF_UNTIL
    from . import cloud
    s = cloud.settings(cfg)
    if s["provider"] != "gemini" or not s["key"] or time.time() < _GEMINI_IMG_OFF_UNTIL:
        return None
    http = client or httpx.Client(timeout=120)
    parts = [{"inline_data": {"mime_type": "image/png" if r.suffix.lower() == ".png" else "image/jpeg",
                              "data": base64.b64encode(r.read_bytes()).decode()}} for r in (refs or [])[:3] if r.exists()]
    if parts:
        prompt = "Use the reference image(s) for the characters' faces, hair and clothes (keep them identical). " + prompt
    body = {"contents": [{"parts": [*parts, {"text": prompt}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": aspect}}}
    quota = 0
    for m in MODELS:
        try:
            r = http.post(f"{API}/models/{m}:generateContent", headers={"x-goog-api-key": s["key"]}, json=body)
        except httpx.HTTPError:
            continue
        if r.status_code == 400 and "imageConfig" in r.text:          # older model: no aspect setting
            try:
                r = http.post(f"{API}/models/{m}:generateContent", headers={"x-goog-api-key": s["key"]},
                              json={**body, "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}})
            except httpx.HTTPError:
                continue
        if r.status_code == 429:
            quota += 1
        if r.status_code != 200:
            continue
        for p in r.json().get("candidates", [{}])[0].get("content", {}).get("parts", []):
            data = (p.get("inlineData") or p.get("inline_data") or {}).get("data")
            if data:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(base64.b64decode(data))
                return out
    if quota == len(MODELS):
        _GEMINI_IMG_OFF_UNTIL = time.time() + 1800
    return None


def pollinations_key(cfg: Config) -> str:
    from . import cloud
    try:
        import json
        d = json.loads(cloud._path(cfg).read_text(encoding="utf-8"))
        if d.get("pollinations_key"):
            return str(d["pollinations_key"])
    except Exception:
        pass
    return os.environ.get("POLLINATIONS_API_KEY", "")


def pollinations_image(cfg: Config, prompt: str, out: Path, W: int, H: int, seed: int = 0, negative: str = "",
                       budget_s: float = 150.0, client: httpx.Client | None = None) -> Path | None:
    """Free Flux image (no key). Waits out the free rate limit ('Retry after N s') within budget_s."""
    q = {"width": W, "height": H, "seed": seed or 42, "nologo": "true", "model": "flux", "enhance": "false"}
    if negative:
        q["negative"] = negative[:200]
    url = POLL + urllib.parse.quote(prompt[:1500]) + "?" + urllib.parse.urlencode(q)
    key = pollinations_key(cfg)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    http = client or httpx.Client(timeout=180, follow_redirects=True)
    end = time.time() + budget_s
    while True:
        try:
            r = http.get(url, headers=headers)
        except httpx.HTTPError:
            r = None
        if r is not None and r.status_code == 200 and r.headers.get("content-type", "").startswith("image"):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(r.content)
            return out
        wait = 20.0
        if r is not None:
            m = re.search(r"[Rr]etry after (\d+)", r.text or "")
            wait = float(m.group(1)) + 2 if m else (20.0 if r.status_code in (402, 429, 503) else 0)
            if r.status_code not in (402, 429, 500, 502, 503, 504):
                return None
        if not wait or time.time() + wait > end:
            return None
        time.sleep(wait)
