"""run_python: the assistant writes and runs a Python script itself when no ready-made tool fits (batch file work, image/video
processing with ffmpeg/PIL/numpy, data cleanup, calculations, quick checks). Runs in the workspace folder, with a time limit,
no console window; the script is kept in scripts/ so the user can see and reuse it. Needs the 'Build and run its own tools'
permission (the user's Permissions panel), like create_tool."""
from __future__ import annotations
import os
import subprocess
import sys
import time
from .base import register, Ctx


@register("run_python", "Write and RUN a Python script on this PC (in the workspace folder) when no other tool fits: batch work on files, "
          "image/video processing (ffmpeg via subprocess, PIL, numpy, opencv), data cleanup, maths, checks. code: the full script "
          "(print the results you need). Installed: numpy, PIL, cv2, httpx; ffmpeg on PATH. Missing library -> pip_install first. "
          "Returns stdout/stderr and the new files it wrote.",
          {"code": {"type": "string"}, "timeout": {"type": "integer"}}, ("code",))
def run_python(ctx: Ctx, code: str, timeout: int = 300) -> str:
    from .. import runtime
    if runtime.frozen():
        raise RuntimeError("run_python needs the Python install (the packaged .exe cannot run scripts); use the other tools")
    ws = ctx.workspace
    d = ws / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"run_{time.strftime('%Y%m%d_%H%M%S')}.py"
    path.write_text(code, encoding="utf-8")
    before = {p for p in ws.rglob("*") if p.is_file() and "_screens" not in p.parts}
    t0 = time.time()
    flags = 0x08000000 if os.name == "nt" else 0                       # CREATE_NO_WINDOW
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        r = subprocess.run([sys.executable, str(path)], cwd=ws, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=max(5, min(int(timeout or 300), 1800)), creationflags=flags, env=env)
    except subprocess.TimeoutExpired:
        return f"ERROR: the script ran longer than {timeout} s and was stopped ({ctx.rel(path)})"
    new = sorted(ctx.rel(p) for p in ws.rglob("*") if p.is_file() and p not in before and p != path and "_screens" not in p.parts)
    for f in new[:20]:
        if f.startswith("exports/"):
            ctx.outputs.append(f)
    out = (r.stdout or "")[-3000:]
    err = (r.stderr or "")[-1500:]
    status = "ok" if r.returncode == 0 else f"FAILED (exit {r.returncode})"
    return (f"ran {ctx.rel(path)}: {status} in {time.time() - t0:.1f} s"
            f"{chr(10) + 'stdout:' + chr(10) + out if out.strip() else ''}{chr(10) + 'stderr:' + chr(10) + err if err.strip() else ''}"
            f"{chr(10) + 'new files: ' + ', '.join(new[:20]) if new else ''}")
