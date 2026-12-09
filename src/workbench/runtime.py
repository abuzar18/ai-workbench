"""Where things live, and how to start helper processes, in both modes: plain Python and the frozen Workbench.exe."""
from __future__ import annotations
import os
import shutil
import sys
import tempfile
from pathlib import Path


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_dir() -> Path:
    """Read-only files shipped inside the app (default config, agents, prompts, UI page)."""
    if frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=d):
            return True
    except OSError:
        return False


def app_root() -> Path:
    """Folder holding YOUR files: config.yaml, agents/, prompts/, data/. Next to the exe if writable, else %LOCALAPPDATA%."""
    if not frozen():
        return Path(__file__).resolve().parents[2]
    exe_dir = Path(sys.executable).resolve().parent
    if _writable(exe_dir):
        return exe_dir
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Workbench"
    base.mkdir(parents=True, exist_ok=True)
    return base


def first_run(root: Path | None = None) -> Path:
    """Copy the default config/agents/prompts next to the exe the first time. Never overwrites anything you edited."""
    root = root or app_root()
    if not frozen() and root == resource_dir():
        return root
    src = resource_dir()
    for name in ("config.yaml", "agents", "prompts"):
        s, d = src / name, root / name
        if not s.exists():
            continue
        if s.is_dir():
            for f in s.rglob("*"):
                if f.is_file():
                    t = d / f.relative_to(s)
                    if not t.exists():
                        t.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, t)
        elif not d.exists():
            shutil.copy2(s, d)
    (root / "data").mkdir(exist_ok=True)
    return root


def spawn_cmd(*args: str) -> list[str]:
    """Command line that re-launches this app in a helper mode, e.g. spawn_cmd('--job', id)."""
    if frozen():
        return [sys.executable, *args]
    flag_map = {"--job": ["-m", "workbench.jobrun"], "--say": ["-m", "workbench.cli", "say"],
                "--custom-run": [str(Path(__file__).with_name("custom_runner.py"))]}
    return [sys.executable, *flag_map[args[0]], *args[1:]]


def hide_console_windows() -> None:
    """Windows: every child process (powershell, taskkill, nvidia-smi, python helpers) opens a visible black console unless told not to.
    Patch subprocess once per process so none of them ever does."""
    import subprocess
    if os.name != "nt" or getattr(subprocess.Popen, "_wb_hidden", False):
        return
    orig = subprocess.Popen.__init__

    def init(self, *a, **kw):
        if kw.get("creationflags", 0) & 0x00000008:                             # DETACHED_PROCESS = a GUI app we launch on purpose (the agent browser, Ollama): must stay visible
            return orig(self, *a, **kw)
        kw["creationflags"] = kw.get("creationflags", 0) | 0x08000000          # CREATE_NO_WINDOW
        if kw.get("startupinfo") is None:
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0                                                  # SW_HIDE
            kw["startupinfo"] = si
        orig(self, *a, **kw)
    subprocess.Popen.__init__ = init
    subprocess.Popen._wb_hidden = True
