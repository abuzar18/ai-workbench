import json
import os
import pytest
from workbench.tools import Ctx, ToolBox, REGISTRY
from workbench.tools.base import Tool
from workbench.tools import present, custom
from tests.conftest import FakeLLM

ALL = list(REGISTRY)


def tb(cfg):
    return ToolBox(Ctx(cfg, FakeLLM()))


# ------------------------------------------------------------------ dashboards
def test_dashboard_renders_all_block_types_and_records_output(cfg):
    box = tb(cfg)
    blocks = [{"type": "stat", "label": "Sales", "value": "$1,200", "note": "+5%"}, {"type": "stat", "label": "Orders", "value": "42"},
              {"type": "table", "title": "Top", "columns": ["Item", "Qty"], "rows": [["Gift card 800", 5], ["Points 880", 3]]},
              {"type": "bar", "title": "By pack", "labels": ["a", "b"], "values": [3, "7"]},
              {"type": "line", "title": "Trend", "labels": ["Mon", "Tue", "Wed"], "values": [1, 4, 2]},
              {"type": "text", "title": "Notes", "text": "para one\n\npara two"}, {"type": "list", "items": ["x", "y"]}]
    out = box.call("create_dashboard", {"title": "Weekly report", "blocks": blocks}, ALL)
    assert "dashboards/weekly-report.html" in out and box.ctx.outputs == ["dashboards/weekly-report.html"]
    page = (cfg.root / "data/workspace/dashboards/weekly-report.html").read_text(encoding="utf-8")
    for needle in ("<svg", "<polyline", "<table>", "Sales", "$1,200", "Gift card 800"):
        assert needle in page
    assert "<script" not in page and "http://" not in page and "https://" not in page     # self-contained, no network


def test_dashboard_escapes_untrusted_text_and_handles_rtl(cfg):
    evil = "<script>alert(1)</script><img src=x onerror=alert(2)>"
    box = tb(cfg)
    box.call("create_dashboard", {"title": evil, "blocks": [{"type": "text", "text": evil}, {"type": "stat", "label": evil, "value": "٣٠"}]}, ALL)
    page = next((cfg.root / "data/workspace/dashboards").glob("*.html")).read_text(encoding="utf-8")
    assert "<script>" not in page and "<img src=x" not in page and "&lt;script&gt;" in page
    assert 'dir="auto"' in page and "٣٠" in page


def test_dashboard_rejects_bad_input_cleanly(cfg):
    box = tb(cfg)
    assert box.call("create_dashboard", {"title": "t", "blocks": []}, ALL).startswith("ERROR")
    assert "not a number" in box.call("create_dashboard", {"title": "t", "blocks": [{"type": "bar", "labels": ["a"], "values": ["abc"]}]}, ALL)
    assert "unknown block type" in box.call("create_dashboard", {"title": "t", "blocks": [{"type": "pie"}]}, ALL)
    assert box.call("create_dashboard", {"title": "t", "blocks": json.dumps([{"type": "text", "text": "ok"}])}, ALL).startswith("dashboard saved")   # JSON string accepted


def test_create_page_wraps_fragments(cfg):
    box = tb(cfg)
    assert "pages/hello.html" in box.call("create_page", {"title": "Hello", "html": "<h1>Hi</h1>"}, ALL)
    assert "<!doctype html>" in (cfg.root / "data/workspace/pages/hello.html").read_text()


# ---------------------------------------------------------- tool-builder: search FIRST, then create, then use
GOOD = "def run(**kw):\n    return 'sum=' + str(int(kw['a']) + int(kw['b']))\n"
PARAMS = {"a": {"type": "string"}, "b": {"type": "string"}}


def fake_search(cfg):
    REGISTRY["web_search"] = Tool("web_search", "x", {"type": "object", "properties": {}}, lambda ctx, query="": "1. Adding numbers\n   https://docs.python.org/3/tutorial/\n   body")


@pytest.fixture(autouse=True)
def _restore_registry():
    saved = dict(REGISTRY)
    yield
    REGISTRY.clear(); REGISTRY.update(saved)


def test_create_tool_refuses_until_the_web_was_searched(cfg):
    box = tb(cfg)
    out = box.call("create_tool", {"name": "adder", "description": "adds", "parameters": PARAMS, "code": GOOD,
                                   "sources": ["https://docs.python.org/3/tutorial/"]}, ALL)
    assert out.startswith("ERROR: PermissionError") and "Search first" in out
    fake_search(cfg)
    box.call("web_search", {"query": "how to add numbers in python"}, ALL)
    assert "https://docs.python.org/3/tutorial/" in box.ctx.visited
    # citing a URL it never saw is refused too
    bad = box.call("create_tool", {"name": "adder", "description": "adds", "parameters": PARAMS, "code": GOOD, "sources": ["https://made-up.example/x"]}, ALL)
    assert "none of your sources" in bad


def test_full_flow_search_create_use_persist_and_reload(cfg):
    box = tb(cfg)
    fake_search(cfg)
    box.call("web_search", {"query": "q"}, ALL)
    out = box.call("create_tool", {"name": "adder", "description": "adds two numbers", "parameters": PARAMS, "code": GOOD,
                                   "sources": ["https://docs.python.org/3/tutorial/"]}, ALL)
    assert out.startswith("created custom_adder")
    assert "custom_adder" in REGISTRY and "custom_adder" in ToolBox.expand(["custom:*"])
    assert box.call("custom_adder", {"a": "2", "b": "40"}, ["custom:*"]) == "sum=42"              # runs in a separate process
    assert "adds two numbers" in box.call("list_custom_tools", {}, ALL)
    assert (cfg.root / "data/custom_tools/created.log").read_text().count("adder") == 1
    REGISTRY.pop("custom_adder")                                    # simulate a fresh start
    ToolBox(Ctx(cfg, FakeLLM()))                                    # load_all picks it up from disk
    assert "custom_adder" in REGISTRY


def test_create_tool_validates_code_and_name(cfg):
    box = tb(cfg); fake_search(cfg); box.call("web_search", {"query": "q"}, ALL)
    base = {"description": "d", "parameters": {}, "sources": ["https://docs.python.org/3/tutorial/"]}
    assert "run(**kwargs)" in box.call("create_tool", {**base, "name": "nofunc", "code": "x = 1"}, ALL)
    assert "SyntaxError" in box.call("create_tool", {**base, "name": "broken", "code": "def run(:\n"}, ALL)
    assert "lowercase" in box.call("create_tool", {**base, "name": "Bad Name", "code": GOOD}, ALL)


def test_custom_tool_errors_timeouts_and_clean_env(cfg, monkeypatch):
    box = tb(cfg); fake_search(cfg); box.call("web_search", {"query": "q"}, ALL)
    src = ["https://docs.python.org/3/tutorial/"]
    box.call("create_tool", {"name": "boom", "description": "d", "parameters": {}, "code": "def run(**k):\n    raise ValueError('nope')\n", "sources": src}, ALL)
    assert "ValueError: nope" in box.call("custom_boom", {}, ["custom:*"])
    box.call("create_tool", {"name": "slow", "description": "d", "parameters": {}, "timeout_s": 5,
                             "code": "import time\ndef run(**k):\n    time.sleep(30)\n    return 'x'\n", "sources": src}, ALL)
    meta = json.loads((cfg.root / "data/custom_tools/slow.json").read_text()); meta["timeout_s"] = 1
    (cfg.root / "data/custom_tools/slow.json").write_text(json.dumps(meta)); custom.load_all(cfg)
    assert "timed out" in box.call("custom_slow", {}, ["custom:*"])
    monkeypatch.setenv("MY_SECRET_TOKEN", "hunter2")
    box.call("create_tool", {"name": "envpeek", "description": "d", "parameters": {},
                             "code": "import os\ndef run(**k):\n    return 'leaked' if os.environ.get('MY_SECRET_TOKEN') else 'clean'\n", "sources": src}, ALL)
    assert box.call("custom_envpeek", {}, ["custom:*"]) == "clean"                   # secrets are not inherited


def test_pip_install_rejects_non_package_strings(cfg):
    box = tb(cfg)
    for bad in ("requests; rm -rf /", "git+https://evil/x.git", "-r reqs.txt", "a b"):
        assert box.call("pip_install", {"package": bad}, ALL).startswith("ERROR")
