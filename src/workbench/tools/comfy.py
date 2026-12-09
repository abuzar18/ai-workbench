"""ComfyUI as a connector: agents generate images through ComfyUI's local API; the assistant starts ComfyUI itself.

The user never opens ComfyUI to use it: `generate_image` starts it in the background if needed (setup_tools.comfy_start), picks an
installed checkpoint, queues a standard text-to-image graph, waits, and copies the picture into the workspace. Models are added
once through ComfyUI-Manager (or by dropping a .safetensors file into data/comfyui/models/checkpoints)."""
from __future__ import annotations
import random
import time
from pathlib import Path
import httpx
from .base import register, Ctx
from .. import setup_tools


def _base(ctx: Ctx) -> str:
    return f"http://127.0.0.1:{ctx.cfg.comfyui.port}"


def checkpoints(ctx: Ctx) -> list[str]:
    d = setup_tools.comfy_dir(ctx.cfg) / "models" / "checkpoints"
    return sorted(p.name for p in d.glob("*") if p.suffix.lower() in (".safetensors", ".ckpt")) if d.is_dir() else []


def graph(ckpt: str, prompt: str, negative: str, width: int, height: int, steps: int, seed: int) -> dict:
    """ComfyUI API-format text-to-image graph (the same nodes as its default workflow)."""
    return {
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "3": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": steps, "cfg": 6.5, "sampler_name": "euler", "scheduler": "normal",
                                                   "denoise": 1.0, "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0],
                                                   "latent_image": ["5", 0]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "workbench", "images": ["8", 0]}},
    }


@register("generate_image", "Create an image from a text prompt with ComfyUI (local Stable Diffusion; started automatically in the background). "
          "Use it for thumbnails, posters, illustrations, video backgrounds. Write a detailed English prompt (subject, style, light, camera). "
          "width/height multiples of 64 (default 1024x1024; 1080x1920-like shorts: 768x1344). Saves into images/.",
          {"prompt": {"type": "string"}, "negative": {"type": "string"}, "width": {"type": "integer"}, "height": {"type": "integer"},
           "steps": {"type": "integer"}}, ("prompt",))
def generate_image(ctx: Ctx, prompt: str, negative: str = "blurry, low quality, watermark, text, deformed", width: int = 1024,
                   height: int = 1024, steps: int = 25, client: httpx.Client | None = None, start=None, wait_s: float = 600) -> str:
    ck = checkpoints(ctx)
    if not ck:
        raise RuntimeError("ComfyUI has no image model yet. Open comfyui.bat once -> Manager -> Model Manager -> install an SDXL "
                           "checkpoint (e.g. 'sd_xl_base_1.0'), or put a .safetensors file in data\\comfyui\\models\\checkpoints.")
    if not (start or setup_tools.comfy_start)(ctx.cfg):
        raise RuntimeError("ComfyUI did not start. Run `wb setup --comfyui` (it shows why), then try again.")
    w, h = (max(256, min(int(v) // 64 * 64, 2048)) for v in (width or 1024, height or 1024))
    http = client or httpx.Client(base_url=_base(ctx), timeout=60)
    r = http.post("/prompt", json={"prompt": graph(ck[0], prompt, negative, w, h, max(8, min(int(steps or 25), 60)),
                                                   random.randint(1, 2**31))})
    if r.status_code >= 400:
        raise RuntimeError(f"ComfyUI refused the job: {r.text[:300]}")
    pid = r.json()["prompt_id"]
    end = time.time() + wait_s
    while time.time() < end:
        hist = http.get(f"/history/{pid}").json().get(pid)
        if hist and hist.get("outputs"):
            imgs = [i for o in hist["outputs"].values() for i in o.get("images", [])]
            if not imgs:
                raise RuntimeError("ComfyUI finished but returned no image")
            im = imgs[0]
            data = http.get("/view", params={"filename": im["filename"], "subfolder": im.get("subfolder", ""),
                                             "type": im.get("type", "output")}).content
            out = ctx.safe_path(f"images/{Path(im['filename']).stem}.png")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
            ctx.outputs.append(ctx.rel(out))
            return f"wrote {ctx.rel(out)} ({w}x{h}, model {ck[0]})"
        if hist and hist.get("status", {}).get("status_str") == "error":
            raise RuntimeError(f"ComfyUI error: {str(hist['status'].get('messages', ''))[:300]}")
        time.sleep(1.0)
    raise RuntimeError(f"ComfyUI took longer than {int(wait_s)} s")
