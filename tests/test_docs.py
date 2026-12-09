import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _graph():
    spec = importlib.util.spec_from_file_location("make_graph", ROOT / "scripts" / "make_graph.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_code_graph_lists_every_module_and_tool():
    g = _graph().build()
    files = {p.relative_to(ROOT).as_posix() for p in (ROOT / "src" / "workbench").rglob("*.py") if "__pycache__" not in p.parts}
    assert {m["file"] for m in g["modules"]} == files
    tools = {t["tool"] for m in g["modules"] for t in m["tools"]}
    assert {"win_scan", "browser_read_all", "import_file", "media_key", "web_search"} <= tools
    assert len(g["routes"]) >= 10 and any(a["name"] == "computer_operator" for a in g["agents"])


def test_committed_docs_are_not_stale():
    on_disk = json.loads((ROOT / "docs" / "code-graph.json").read_text(encoding="utf-8"))
    now = _graph().build()
    assert {m["file"] for m in on_disk["modules"]} == {m["file"] for m in now["modules"]}, "run: python scripts/make_graph.py"
    assert {t["tool"] for m in on_disk["modules"] for t in m["tools"]} == {t["tool"] for m in now["modules"] for t in m["tools"]}, "run: python scripts/make_graph.py"


def test_agent_docs_exist_and_cover_the_hard_rules():
    a = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for needle in ("docs/CODE_MAP.md", "num_ctx", "4000 chars", "hide_console_windows", "SAFEGUARD", "win_scan"):
        assert needle in a, needle
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()[1:] == a.splitlines()[1:]
    for f in ("ARCHITECTURE.md", "CHANGELOG.md", "PROJECT_REPORT.md", "CODE_MAP.md", "DEPENDENCY_GRAPH.md"):
        assert (ROOT / "docs" / f).stat().st_size > 500
