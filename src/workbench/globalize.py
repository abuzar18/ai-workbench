"""Move this install's `data\\` folder (voice models, ComfyUI, memory, chats, settings) to ONE permanent place and link it back,
so every new unzipped version / re-install keeps using the same models and memory: nothing is downloaded twice.

    python -m workbench.cli globalize [--dir PATH]        (or double-click globalize.bat)

Safe to run in every folder and repeatedly: it merges, never overwrites, never deletes (leftovers are renamed `data.leftover-<time>`).
Python libraries (pip) are already global; the Whisper model lives in the Hugging Face cache, also global."""
from __future__ import annotations
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def _pointer() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "AIWorkbench" / "home.txt"


def default_target(root: Path | None = None) -> Path:
    """WB_HOME, else the place chosen by the first install (remembered in home.txt so EVERY version agrees), else <install drive>\\AIWorkbench\\data
    (same drive = the move is an instant rename, no 5 GB copy), else %LOCALAPPDATA%."""
    if os.environ.get("WB_HOME"):
        return Path(os.environ["WB_HOME"]) / "data"
    try:
        t = _pointer().read_text(encoding="utf-8").strip()
        if t:
            return Path(t)
    except OSError:
        pass
    if root is not None and os.name == "nt" and Path(root).anchor:
        cand = Path(Path(root).resolve().anchor) / "AIWorkbench" / "data"
        try:
            cand.mkdir(parents=True, exist_ok=True)
            return cand
        except OSError:
            pass
    return _pointer().parent / "data"


def remember(target: Path) -> None:
    try:
        _pointer().parent.mkdir(parents=True, exist_ok=True)
        _pointer().write_text(str(target), encoding="utf-8")
    except OSError:
        pass


def auto(root: Path, say=lambda *_: None) -> None:
    """Called at every start: if this folder's data\\ is not yet the shared one, make it so. Never raises, never blocks a start on failure."""
    if os.environ.get("WB_NO_GLOBAL"):
        return
    try:
        if (Path(root) / "data").exists() and _is_link(Path(root) / "data"):
            return
        from .locks import file_lock
        lock = Path(root) / ".globalize.lock"
        with file_lock(lock, timeout=120) as got:             # overlay + web server started together: only one does the move
            if got and not _is_link(Path(root) / "data"):
                globalize(Path(root), None, say=say)
            elif not got:
                say("(another Workbench window is setting up the shared data folder)")
    except Exception as e:
        say(f"(shared data folder not set up: {e})")


def _is_link(p: Path) -> bool:
    if p.is_symlink():
        return True
    if os.name == "nt":                                    # junctions are not symlinks to Python 3.11
        try:
            return bool(os.lstat(p).st_file_attributes & 0x400)         # FILE_ATTRIBUTE_REPARSE_POINT
        except (OSError, AttributeError):
            return False
    return False


def make_link(link: Path, target: Path) -> None:
    if os.name == "nt":                                    # directory junction: needs no admin rights, works for every program
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("could not create the link: " + (r.stdout + r.stderr).strip())
    else:
        os.symlink(target, link, target_is_directory=True)


def globalize(root: Path, target: Path | None = None, say=print, link=make_link) -> dict:
    root = Path(root)
    target = Path(target or default_target(root))
    data = root / "data"
    if data.exists() and _is_link(data):
        say(f"already global: {data} -> {os.path.realpath(data)}")
        return {"status": "already", "target": str(os.path.realpath(data)), "moved": [], "kept": []}
    target.parent.mkdir(parents=True, exist_ok=True)
    moved, kept = [], []
    src = root / "data.moving"
    if data.exists():
        try:
            data.rename(src)                                 # fails at once if a program still has files open in data\: nothing has changed then
        except OSError as e:
            raise RuntimeError(f"data\\ is in use ({e}). Close Workbench, the overlay and ComfyUI, then run again.") from e
        try:
            if not target.exists() or not any(target.iterdir()):
                if target.exists():
                    target.rmdir()
                try:
                    os.rename(src, target)                   # same drive: instant, whole folder
                    moved = [p.name for p in target.iterdir()]
                    src = None
                except OSError:
                    target.mkdir(parents=True, exist_ok=True)
            if src is not None:
                target.mkdir(parents=True, exist_ok=True)
                for item in sorted(src.iterdir()):
                    dst = target / item.name
                    if dst.exists():
                        kept.append(item.name)               # the global copy wins; the local one is set aside below
                        continue
                    say(f"moving {item.name} (one time) ...")
                    shutil.move(str(item), str(dst))
                    moved.append(item.name)
                if any(src.iterdir()):
                    side = root / f"data.leftover-{time.strftime('%Y%m%d-%H%M%S')}"
                    src.rename(side)
                    say(f"{len(kept)} item(s) already existed in the global folder and were kept there; yours were set aside in {side.name}")
                else:
                    src.rmdir()
        except Exception:
            if src is not None and src.exists() and not data.exists():
                src.rename(data)                             # put it back: a failed move must never leave an install without its data
            raise
    else:
        target.mkdir(parents=True, exist_ok=True)
    make_link(data, target)
    remember(target)
    say(f"data folder is now shared: {data} -> {target}")
    return {"status": "linked", "target": str(target), "moved": moved, "kept": kept}
