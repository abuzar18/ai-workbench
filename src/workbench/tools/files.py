from pathlib import Path
from .base import register, Ctx


@register("read_file", "Read a text file from the workspace. Use start/length to page through big files.",
          {"path": {"type": "string"}, "start": {"type": "integer"}, "length": {"type": "integer"}}, ("path",))
def read_file(ctx: Ctx, path: str, start: int = 0, length: int = 3000) -> str:
    p = ctx.safe_path(path)
    text = p.read_text(encoding="utf-8", errors="replace")
    return text[start:start + min(length, 3400)] + ("" if start + length >= len(text) else f"\n...[{len(text)} chars total]")


@register("write_file", "Write (or overwrite) a text file inside the workspace.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ("path", "content"))
def write_file(ctx: Ctx, path: str, content: str) -> str:
    p = ctx.safe_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    ctx.outputs.append(ctx.rel(p))
    return f"wrote {len(content)} chars to {ctx.rel(p)}"


@register("list_files", "List files in a workspace folder.", {"subdir": {"type": "string"}})
def list_files(ctx: Ctx, subdir: str = ".") -> str:
    p = ctx.safe_path(subdir)
    items = sorted(p.rglob("*"))[:80]
    return "\n".join(ctx.rel(i) + ("/" if i.is_dir() else "") for i in items) or "(empty)"


MEDIA_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".dvr", ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg",
             ".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf", ".docx", ".txt", ".md", ".csv", ".xlsx"}


@register("import_file", "Find a file the user mentions by (part of) its name anywhere in their Downloads, Videos, Desktop, Documents, Pictures or Music folders "
          "and copy it into the workspace (uploads/ folder; files already in the workspace are found first) so the other tools can use it. Returns the workspace path. Use this BEFORE editing a clip or reading a document the user "
          "names, e.g. 'the valorant clip', 'resume.pdf'. With an empty name it lists the newest media files.",
          {"name": {"type": "string"}}, ("name",))
def import_file(ctx: Ctx, name: str = "") -> str:
    import os
    import shutil
    home = Path(os.path.expanduser("~"))
    roots = [home / d for d in ("Downloads", "Videos", "Desktop", "Documents", "Pictures", "Music")] + [Path(p) for p in ctx.cfg.computer.media_dirs]
    want = "".join(c for c in name.lower() if c.isalnum())
    # 1) already in the workspace (uploaded with Add files, or a clips/... path from the task): use it, no copy
    ws = ctx.workspace
    direct = (ws / name.strip().replace("\\", "/")).resolve() if name.strip() else None
    if direct and direct.is_file() and ws in direct.parents:
        return f"already in the workspace: {ctx.rel(direct)}"
    if want:
        base = "".join(c for c in Path(name).name.lower() if c.isalnum())
        here = sorted((p for p in ws.rglob("*") if p.is_file() and p.suffix.lower() in MEDIA_EXT
                       and (base in "".join(c for c in p.name.lower() if c.isalnum()))), key=lambda p: -p.stat().st_mtime)
        if here:
            return f"already in the workspace: {ctx.rel(here[0])}" + (
                f" (also: {', '.join(ctx.rel(p) for p in here[1:4])})" if len(here) > 1 else "")
    found = []
    for r in roots:
        if not r.is_dir():
            continue
        for dp, dn, fs in os.walk(r):
            dn[:] = [d for d in dn if not d.startswith(".") and d.lower() not in ("node_modules", "appdata", "$recycle.bin")][:50]
            if dp.count(os.sep) - str(r).count(os.sep) > 3:
                dn[:] = []
            for f in fs:
                ext = os.path.splitext(f)[1].lower()
                if ext in MEDIA_EXT and (not want or want in "".join(c for c in f.lower() if c.isalnum())):
                    fp = Path(dp) / f
                    try:
                        found.append((fp.stat().st_mtime, fp))
                    except OSError:
                        pass
    found.sort(reverse=True)
    if not found:
        return f"No file matching '{name}' in Downloads/Videos/Desktop/Documents/Pictures/Music. Ask the user for the exact file name, or to add it with the Add files button in the UI."
    if not want:
        return "Newest files:\n" + "\n".join(f"- {p.name}  ({p.parent.name})" for _, p in found[:15])
    src = found[0][1]
    dst_dir = ctx.workspace / "uploads"
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    others = "; ".join(p.name for _, p in found[1:4])
    return f"copied '{src.name}' from {src.parent} to {ctx.rel(dst)}" + (f". Other matches: {others}" if others else "")
