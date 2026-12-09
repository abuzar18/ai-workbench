"""Build a CLEAN release zip you can hand to someone else (or sell): no chats, no memory, no knowledge base, no jobs, no
browser sign-ins, no logs. Run:  python scripts/package_release.py [out.zip]
Everything under data/ and any *.log / *.sqlite / overlay prefs is excluded on purpose."""
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"data", ".git", ".venv", ".buildenv", "build", "dist", "__pycache__", ".pytest_cache", "node_modules", "release", "workbench.egg-info", "ai_workbench.egg-info"}
SKIP_SUFFIX = {".pyc", ".log", ".sqlite", ".zip"}


def main(out: str | None = None) -> Path:
    out_p = Path(out) if out else ROOT.parent / "workbench-release.zip"
    n = 0
    with zipfile.ZipFile(out_p, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(ROOT.rglob("*")):
            rel = p.relative_to(ROOT)
            if not p.is_file() or any(part in SKIP_DIRS or part.endswith(".egg-info") for part in rel.parts) or p.suffix in SKIP_SUFFIX:
                continue
            z.write(p, Path("workbench") / rel)
            n += 1
        z.writestr("workbench/data/.keep", "")
    print(f"{n} files -> {out_p}  (no personal data included)")
    return out_p


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
