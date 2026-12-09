"""Real MOTION for story shots and cinematic clips: characters, hands and camera actually move (not a zoom on a still).

Best source first (each returns the written .mp4 or None, never raises for "not available"):
1. Gemini Omni Flash (gemini-omni-1.2-flash, Interactions API): image-to-video with up to 6 reference images (character sheets keep
   faces the same), 3-15 s, native audio, 9:16 or 16:9. Needs a paid Gemini tier (free tier = 0 requests/day; measured).
2. Wan 2.2 TI2V 5B in the local ComfyUI (image-to-video, runs on an 8 GB GPU with offloading; free, a few minutes per clip).
   Models (18 GB): `wb setup --wan` downloads them into data/comfyui/models (resumable).
3. The caller falls back to the still image with a camera move (cinema.move_filter)."""
from __future__ import annotations
import base64
import random
import time
from pathlib import Path
import httpx
from .config import Config

API = "https://generativelanguage.googleapis.com/v1beta"
OMNI = ("gemini-omni-1.2-flash", "gemini-omni-1.1-flash")
_OMNI_OFF_UNTIL = 0.0
WAN_FILES = {  # file -> (models subfolder, url)  [Comfy-Org repackaged, checked: 10.0 / 6.74 / 1.41 GB]
    "wan2.2_ti2v_5B_fp16.safetensors": ("diffusion_models",
        "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors"),
    "umt5_xxl_fp8_e4m3fn_scaled.safetensors": ("text_encoders",
        "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
    "wan2.2_vae.safetensors": ("vae",
        "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors"),
}
WAN_NEGATIVE = ("static, frozen, still image, blurry, low quality, distorted face, extra fingers, deformed hands, morphing, flicker, "
                "text, subtitles, watermark")


# ------------------------------------------------------------------ 1. Gemini Omni Flash
def omni_clip(cfg: Config, prompt: str, out: Path, image: Path | None = None, refs: list[Path] | None = None,
              seconds: int = 5, aspect: str = "9:16", resolution: str = "720p", client: httpx.Client | None = None) -> Path | None:
    global _OMNI_OFF_UNTIL
    from . import cloud
    s = cloud.settings(cfg)
    if s["provider"] != "gemini" or not s["key"] or time.time() < _OMNI_OFF_UNTIL:
        return None
    items = []
    for p in ([image] if image else []) + list(refs or [])[:5]:
        if p and Path(p).exists():
            items.append({"type": "image", "mime_type": "image/png" if Path(p).suffix.lower() == ".png" else "image/jpeg",
                          "data": base64.b64encode(Path(p).read_bytes()).decode()})
    text = prompt
    if image:
        text = ("Animate the FIRST image as the opening frame of the shot; the other images are character references (keep faces, "
                "hair and clothes identical). " + prompt)
    body = {"input": [*items, {"type": "text", "text": text}] if items else text,
            "response_format": {"type": "video", "aspect_ratio": aspect if aspect in ("9:16", "16:9") else "9:16",
                                "duration": f"{max(3, min(int(seconds), 15))}s", "resolution": resolution},
            "store": False, "background": False, "stream": False}
    http = client or httpx.Client(timeout=600)
    for m in OMNI:
        try:
            r = http.post(f"{API}/interactions", headers={"x-goog-api-key": s["key"]}, json={**body, "model": m})
        except httpx.HTTPError:
            continue
        if r.status_code == 429:                                # free tier: 0 requests/day -> do not ask again for a while
            _OMNI_OFF_UNTIL = time.time() + 3600
            return None
        if r.status_code != 200:
            continue
        for st in r.json().get("steps", []):
            for c in st.get("content", []) or []:
                if c.get("type") != "video":
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                if c.get("data"):
                    out.write_bytes(base64.b64decode(c["data"]))
                    return out
                if c.get("uri"):
                    v = http.get(c["uri"], headers={"x-goog-api-key": s["key"]}, follow_redirects=True)
                    if v.status_code == 200:
                        out.write_bytes(v.content)
                        return out
    return None


# ------------------------------------------------------------------ 2. Wan 2.2 in the local ComfyUI
def wan_ready(cfg: Config) -> bool:
    from . import setup_tools
    root = setup_tools.comfy_dir(cfg) / "models"
    return all((root / sub / f).exists() for f, (sub, _) in WAN_FILES.items())


def wan_graph(image_name: str, prompt: str, negative: str, W: int, H: int, frames: int, seed: int, steps: int = 20) -> dict:
    """ComfyUI API graph for Wan 2.2 TI2V 5B image-to-video (the official template's nodes). Pure (tested)."""
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "4": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["2", 0]}},
        "7": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"vae": ["3", 0], "width": W, "height": H, "length": frames,
                                                                  "batch_size": 1, "start_image": ["4", 0]}},
        "8": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
        "9": {"class_type": "KSampler", "inputs": {"model": ["8", 0], "seed": seed, "steps": steps, "cfg": 5.0, "sampler_name": "uni_pc",
                                                   "scheduler": "simple", "positive": ["5", 0], "negative": ["6", 0],
                                                   "latent_image": ["7", 0], "denoise": 1.0}},
        "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}},
        "11": {"class_type": "CreateVideo", "inputs": {"images": ["10", 0], "fps": 24}},
        "12": {"class_type": "SaveVideo", "inputs": {"video": ["11", 0], "filename_prefix": "wb_wan", "format": "mp4", "codec": "h264"}},
    }


def wan_clip(cfg: Config, image: Path, prompt: str, out: Path, vertical: bool = True, seconds: float = 3.0,
             wait_s: float = 1500, client: httpx.Client | None = None) -> Path | None:
    from . import setup_tools
    if not wan_ready(cfg) or not image or not Path(image).exists():
        return None
    if not setup_tools.comfy_start(cfg):
        return None
    W, H = (480, 832) if vertical else (832, 480)               # 8 GB GPU: 480p keeps Wan 5B inside VRAM with offloading
    frames = max(25, min(int(seconds * 24) // 4 * 4 + 1, 121))  # Wan wants 4n+1 frames
    http = client or httpx.Client(base_url=f"http://127.0.0.1:{cfg.comfyui.port}", timeout=60)
    up = http.post("/upload/image", files={"image": (Path(image).name, Path(image).read_bytes(), "image/png")},
                   data={"overwrite": "true"})
    if up.status_code >= 400:
        return None
    name = up.json().get("name", Path(image).name)
    r = http.post("/prompt", json={"prompt": wan_graph(name, prompt, WAN_NEGATIVE, W, H, frames, random.randint(1, 2**31))})
    if r.status_code >= 400:
        return None
    pid = r.json()["prompt_id"]
    end = time.time() + wait_s
    while time.time() < end:
        hist = http.get(f"/history/{pid}").json().get(pid)
        if hist and hist.get("outputs"):
            files = [f for o in hist["outputs"].values() for k in ("videos", "images", "gifs") for f in o.get(k, [])]
            vids = [f for f in files if str(f.get("filename", "")).endswith((".mp4", ".webm"))] or files
            if not vids:
                return None
            f = vids[0]
            data = http.get("/view", params={"filename": f["filename"], "subfolder": f.get("subfolder", ""),
                                             "type": f.get("type", "output")}).content
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            return out
        if hist and hist.get("status", {}).get("status_str") == "error":
            return None
        time.sleep(2)
    return None


# ------------------------------------------------------------------ 0. hosted video engine (fal.ai: Seedance, Kling, Veo, Wan...)
FAL = "https://queue.fal.run"
VIDEO_PRESETS = {   # checked on fal.ai (2026-11-21); any other fal model id works too
    "seedance-2.0": "bytedance/seedance-2.0/image-to-video",          # strong action, start + end frame, ~$0.30 per second at 720p
    "seedance-2.5": "bytedance/seedance-2.5/us/image-to-video",       # newest ByteDance, very realistic
    "kling-3": "fal-ai/kling-video/o3/standard/image-to-video",       # multi-shot, up to 15 s
}


def engine(cfg: Config) -> dict | None:
    """The hosted video engine from data/memory/cloud.json {"video": {"service": "fal", "key": "...", "model": "..."}} or FAL_KEY."""
    import json
    import os
    from . import cloud
    try:
        v = json.loads(cloud._path(cfg).read_text(encoding="utf-8")).get("video") or {}
    except (OSError, ValueError):
        v = {}
    key = v.get("key") or os.environ.get("FAL_KEY", "")
    if not key or v.get("enabled") is False:
        return None
    model = v.get("model") or "seedance-2.0"
    return {"service": "fal", "key": key, "model": VIDEO_PRESETS.get(model, model), "audio": bool(v.get("audio", False)),
            "resolution": v.get("resolution", "720p")}


def save_engine(cfg: Config, **changes) -> dict | None:
    import json
    from . import cloud
    p = cloud._path(cfg)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    v = d.get("video") or {}
    v.update({k: x for k, x in changes.items() if x is not None})
    d["video"] = v
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    tmp.replace(p)
    return engine(cfg)


def _data_uri(path: Path) -> str:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def hosted_clip(cfg: Config, image: Path, prompt: str, out: Path, seconds: float = 5.0, vertical: bool = True,
                end_image: Path | None = None, client: httpx.Client | None = None, wait_s: float = 900) -> Path | None:
    """One real action clip from a hosted model (fal queue API: submit -> poll status -> fetch result -> download)."""
    e = engine(cfg)
    if not e or not image or not Path(image).exists():
        return None
    args = {"prompt": prompt, "image_url": _data_uri(Path(image)), "duration": str(int(max(4, min(round(seconds), 15)))),
            "aspect_ratio": "9:16" if vertical else "16:9", "resolution": e["resolution"], "generate_audio": e["audio"]}
    if end_image and Path(end_image).exists():
        args["end_image_url"] = _data_uri(Path(end_image))
    http = client or httpx.Client(timeout=120)
    hdr = {"Authorization": f"Key {e['key']}"}
    r = None
    for drop in ((), ("generate_audio",), ("generate_audio", "resolution"), ("generate_audio", "resolution", "end_image_url"),
                 ("generate_audio", "resolution", "end_image_url", "aspect_ratio")):
        a = {k: v for k, v in args.items() if k not in drop}
        r = http.post(f"{FAL}/{e['model']}", headers=hdr, json=a)
        if r.status_code == 422 and "duration" in r.text and a.get("duration") not in ("5", "10"):
            a["duration"] = "10" if seconds > 7 else "5"           # models with fixed lengths
            r = http.post(f"{FAL}/{e['model']}", headers=hdr, json=a)
        if r.status_code != 422:
            break
    if r is None or r.status_code >= 400:
        raise RuntimeError(f"video engine {e['model']}: {r.status_code if r is not None else '?'} {(r.text if r is not None else '')[:200]}")
    job = r.json()
    status_url = job.get("status_url") or f"{FAL}/{e['model']}/requests/{job['request_id']}/status"
    result_url = job.get("response_url") or f"{FAL}/{e['model']}/requests/{job['request_id']}"
    end = time.time() + wait_s
    while time.time() < end:
        st = http.get(status_url, headers=hdr).json()
        if st.get("status") == "COMPLETED":
            res = http.get(result_url, headers=hdr).json()
            url = (res.get("video") or {}).get("url") or next((v.get("url") for v in res.get("videos", []) if v.get("url")), None)
            if not url:
                raise RuntimeError(f"video engine returned no video: {str(res)[:200]}")
            v = http.get(url, follow_redirects=True, timeout=300)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(v.content)
            return out
        if st.get("status") in ("FAILED", "ERROR"):
            raise RuntimeError(f"video engine failed: {str(st)[:200]}")
        time.sleep(4)
    raise RuntimeError(f"video engine took longer than {int(wait_s)} s")


def last_frame(clip: Path, out: Path) -> Path | None:
    """The final frame of a clip (the next shot starts from it, so the action flows instead of jumping)."""
    import subprocess
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.1", "-i", str(clip), "-frames:v", "1", str(out)],
                       capture_output=True, timeout=120)
    return out if r.returncode == 0 and out.exists() else None


def animate(cfg: Config, image: Path, prompt: str, out: Path, seconds: float = 4.0, refs: list[Path] | None = None,
            vertical: bool = True, end_image: Path | None = None) -> str | None:
    """Real motion for one shot: hosted engine (Seedance/Kling... via fal) -> the provider's video model (Gemini Omni) ->
    local Wan 2.2 -> None (the caller uses the still + a camera move). Returns the engine name."""
    try:
        if hosted_clip(cfg, image, prompt, out, seconds=seconds, vertical=vertical, end_image=end_image):
            return engine(cfg)["model"].split("/")[1] if "/" in engine(cfg)["model"] else engine(cfg)["model"]
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("hosted video failed: %s", e)
    try:                                                     # the connected provider's video model (Gemini Omni today)
        from . import providers
        p = providers.get(cfg)
        if p and p.can("motion") and p.animate(image, prompt, out, seconds=seconds, refs=refs, vertical=vertical):
            return p.name
    except Exception:
        pass
    try:
        if wan_clip(cfg, image, prompt, out, vertical=vertical, seconds=min(seconds, 5.0)):
            return "wan"
    except Exception:
        pass
    return None


def motion_prompt(scene: dict, still_prompt: str) -> str:
    """Video prompts need MOTION words (Google's Omni guide: 'make it move' is weak; describe subject motion + camera + atmosphere).
    Action shots get explicit beats (Seedance/Kling follow timed beats well)."""
    move = str(scene.get("move", "push_in")).replace("_", " ")
    action = str(scene.get("action", "")).strip()
    beats = [str(b).strip() for b in scene.get("beats") or [] if str(b).strip()]
    if beats:
        action = action + ". Beats: " + " Then ".join(beats)
    if str(scene.get("mood", "")) == "action":
        action += ". Fast, powerful, physically real movement with weight and impact, dynamic camera, motion blur on fast moves"
    return (f"Continuous single shot, no cuts. {action}. The characters move naturally: body, hands and face act out the moment, "
            f"natural blinking and breathing, hair and clothes react to movement. Camera: slow {move}. Atmosphere moves too "
            f"(dust, light, rain or smoke if present). Keep the look of the first frame. No text, no subtitles. Scene: {still_prompt}")
