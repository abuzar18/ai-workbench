"""Every `from .module import Name` in the package must resolve (catches typos in rarely-run code like selftest.py)."""
import ast, importlib, sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "workbench"


def test_relative_imports_resolve():
    before = set(sys.modules)
    try:
        _check_imports()
    finally:                                    # importing everything for real (overlay with the real tkinter) must not leak into later tests
        for k in set(sys.modules) - before:
            sys.modules.pop(k, None)
            parent, _, child = k.rpartition(".")
            if parent in sys.modules and getattr(sys.modules[parent], child, None) is not None:
                delattr(sys.modules[parent], child)


def _check_imports():
    bad = []
    for f in SRC.rglob("*.py"):
        rel = f.relative_to(SRC.parent).with_suffix("")
        pkg = ".".join(rel.parts[:-1])
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                base = pkg.split(".")
                base = base[: len(base) - (node.level - 1)]
                modname = ".".join(base + ([node.module] if node.module else []))
                try:
                    mod = importlib.import_module(modname)
                except Exception:
                    continue                                   # optional heavy deps (tkinter etc.) are not this test's business
                for a in node.names:
                    if a.name != "*" and not hasattr(mod, a.name):
                        try:
                            importlib.import_module(f"{modname}.{a.name}")
                        except Exception:
                            bad.append(f"{f.name}:{node.lineno} {modname}.{a.name}")
    assert not bad, bad


def test_bat_files_use_their_own_folder_code():
    """A stale editable install from an older unzipped version must never win over the folder the .bat lives in."""
    for b in SRC.parents[1].glob("*.bat"):
        t = b.read_text(encoding="utf-8")
        if "workbench" in t and "pip install" not in t.replace("pip install --upgrade", ""):
            assert "PYTHONPATH=%~dp0src" in t, b.name


def test_no_control_bytes_in_sources():
    """A `\b` typed through a shell heredoc once became a real backspace byte inside two regexes (silently never matching)."""
    root = SRC.parents[1]
    bad = [str(f.relative_to(root)) for f in [*SRC.rglob("*.py"), *(root / "tests").rglob("*.py"), *(root / "agents").rglob("*.yaml"),
                                                *(root / "agents").rglob("*.md"), *root.glob("*.bat"), *(root / "evals").rglob("*.yaml")]
           if any(chr(c) in f.read_text(encoding="utf-8") for c in (0, 7, 8, 11, 12, 27))]
    assert not bad, bad
