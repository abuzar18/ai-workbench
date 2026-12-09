"""Workspace folders the user can find, and the user's photo gallery (their face for commentary bubbles and avatars).

Folders (inside data/workspace): uploads/ (what you add with 📎), downloads/ (links), edits/ (work in progress),
exports/ (FINISHED videos/images to post), gallery/me/ (your photos + profile.json), images/ (generated pictures).
Old uploads stay readable in clips/."""
from __future__ import annotations
import json
import shutil
from pathlib import Path
from .base import register, Ctx

FOLDERS = {"uploads": "files you added with the 📎 button", "downloads": "videos downloaded from links",
           "edits": "work in progress (cuts, voice tracks, captions)", "exports": "FINISHED videos and images, ready to post",
           "gallery": "your photos (gallery/me = you) used for commentary bubbles and thumbnails",
           "images": "generated pictures"}
IMG = (".jpg", ".jpeg", ".png", ".webp", ".bmp")


def ensure_folders(ws: Path) -> None:
    for f in FOLDERS:
        (ws / f).mkdir(parents=True, exist_ok=True)
    (ws / "gallery" / "me").mkdir(parents=True, exist_ok=True)


def profile(ws: Path, who: str = "me") -> dict:
    p = ws / "gallery" / who / "profile.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"photos": []}


def default_face(ws: Path, who: str = "me") -> str | None:
    """The photo to use when the user says 'my picture' without naming one."""
    pr = profile(ws, who)
    if pr.get("default_face") and (ws / pr["default_face"]).is_file():
        return pr["default_face"]
    pics = sorted((p for p in (ws / "gallery" / who).glob("*") if p.suffix.lower() in IMG), key=lambda p: -p.stat().st_mtime)
    return f"gallery/{who}/{pics[0].name}" if pics else None


@register("gallery_list", "List the user's saved photos (gallery/me = the user themself) with what each is for. Use before making a "
          "commentary bubble, avatar or thumbnail with their face.", {"who": {"type": "string"}}, ())
def gallery_list(ctx: Ctx, who: str = "me") -> str:
    ws = ctx.workspace
    ensure_folders(ws)
    pr = profile(ws, who)
    files = sorted(p.name for p in (ws / "gallery" / who).glob("*") if p.suffix.lower() in IMG)
    if not files:
        return f"no photos in gallery/{who} yet. Ask the user to add one with 📎 and say 'yeh meri photo hai'; then gallery_add."
    uses = {Path(x["path"]).name: x.get("use", "") for x in pr.get("photos", [])}
    return (f"default face: {default_face(ws, who)}\n" + "\n".join(f"- gallery/{who}/{f}  {uses.get(f, '')}" for f in files)
            + (f"\nlook: {pr['look']}" if pr.get("look") else ""))


@register("gallery_add", "Save a photo the user gave (e.g. uploads/me.jpg) into their gallery so every future edit can use it. "
          "who: me (the user) or a name. use: what it is for. default=true makes it the face for commentary bubbles.",
          {"path": {"type": "string"}, "who": {"type": "string"}, "use": {"type": "string"}, "default": {"type": "boolean"}}, ("path",))
def gallery_add(ctx: Ctx, path: str, who: str = "me", use: str = "", default: bool = True) -> str:
    ws = ctx.workspace
    ensure_folders(ws)
    src = ctx.safe_path(path)
    if src.suffix.lower() not in IMG or not src.is_file():
        raise ValueError("give an image file in the workspace (jpg/png/webp)")
    who = "".join(c for c in who.lower() if c.isalnum() or c in "_-") or "me"
    d = ws / "gallery" / who
    d.mkdir(parents=True, exist_ok=True)
    dst = d / src.name
    if src.resolve() != dst.resolve():
        shutil.copy2(src, dst)
    pr = profile(ws, who)
    rel = f"gallery/{who}/{dst.name}"
    pr["photos"] = [p for p in pr.get("photos", []) if p.get("path") != rel] + [{"path": rel, "use": use}]
    if default:
        pr["default_face"] = rel
    (d / "profile.json").write_text(json.dumps(pr, ensure_ascii=False, indent=1), encoding="utf-8")
    return f"saved {rel}" + (" as the default face" if default else "")
