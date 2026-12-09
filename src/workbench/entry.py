"""Single entry point of Workbench.exe (also usable as `python -m workbench.entry`).

  Workbench.exe              UI server + floating mic, in one process (the normal double-click)
  Workbench.exe --ui         UI server only
  Workbench.exe --overlay    floating mic only
  Internal helper modes (started by the app itself): --job <id>, --say <text>, --custom-run <file>
"""
from __future__ import annotations
import os
import sys
import threading
import traceback
from pathlib import Path


def _fix_streams(root: Path) -> None:
    """A windowed exe has no console: sys.stdout/stderr are None and any print() would crash. Send them to a log."""
    log = None
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            if log is None:
                (root / "data").mkdir(exist_ok=True)
                log = open(root / "data" / "workbench.log", "a", encoding="utf-8", buffering=1)
            setattr(sys, name, log)
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _message(title: str, text: str) -> None:
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text[:1500], title, 0x10)
            return
    except Exception:
        pass
    print(f"{title}: {text}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    from . import runtime
    root = runtime.first_run()
    _fix_streams(root)
    os.chdir(root)
    os.environ.setdefault("WB_CONFIG", str(root / "config.yaml"))
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    os.environ.setdefault("PYTHONUTF8", "1")
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv[0] if argv else "--app"

    if mode == "--custom-run":                      # run one custom tool; JSON args on stdin
        sys.argv = ["custom_runner", *argv[1:]]
        from . import custom_runner
        custom_runner.main()
        return 0

    from . import runtime
    runtime.hide_console_windows()
    from .config import load_config
    cfg = load_config()
    if mode not in ("--job",):
        from .globalize import auto
        auto(cfg.root)
    if mode in ("--app", "--ui", "--overlay"):
        from .services import ensure_ollama_background
        ensure_ollama_background(cfg)                # the user never has to start Ollama themselves
    try:
        if mode == "--job":
            from .jobs import run_job
            run_job(cfg, argv[1])
        elif mode == "--say":
            from . import voice
            voice.speak(cfg, " ".join(argv[1:]))
        elif mode == "--overlay":
            from .overlay import run
            run(cfg)
        elif mode == "--ui":
            from . import ui
            ui.serve(cfg)
        else:
            return _app(cfg, root)
    except Exception:
        err = traceback.format_exc()
        (root / "data").mkdir(exist_ok=True)
        (root / "data" / "crash.log").write_text(err, encoding="utf-8")
        if mode not in ("--say", "--job"):          # helper processes must never block on a dialog box
            _message("Workbench crashed", err[-1200:] + f"\n\nFull log: {root / 'data' / 'crash.log'}")
        else:
            print(err, file=sys.stderr)
        return 1
    return 0


def _app(cfg, root: Path) -> int:
    """Normal start: UI server in a background thread, floating mic in the main thread (tkinter needs it)."""
    from . import locks, ui
    if not locks.try_lock(root / "data" / "app.lock"):          # already running: just open the UI
        import webbrowser
        u = root / "data" / "ui.url"
        if u.exists():
            webbrowser.open(u.read_text(encoding="utf-8").strip())
        else:
            _message("Workbench", "Workbench is already running.")
        return 0
    server = ui.serve(cfg, block=False, url_file=root / "data" / "ui.url")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from .overlay import run
        run(cfg)                                                # returns when you close the floating mic
    except ImportError:                                         # no tkinter: UI-only
        threading.Event().wait()
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
