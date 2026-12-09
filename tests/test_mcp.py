"""MCP connectors: a real stdio server process, the tool catalogue, agent tools, the prompt menu, HTTP transport, CLI."""
import json
import sys
from pathlib import Path
import httpx
import pytest
from workbench import mcp_client as mc
from workbench.tools import REGISTRY, Ctx
from workbench.tools.base import ToolBox

FAKE = str(Path(__file__).with_name("fake_mcp_server.py"))


@pytest.fixture
def server(cfg):
    mc.add_server(cfg, "calc", {"command": sys.executable, "args": [FAKE]})
    yield cfg
    mc.close_all()


def test_stdio_server_lists_and_calls_tools(server):
    s = mc.connect(server, "calc")
    assert [t["name"] for t in s.list_tools()] == ["add", "fail"]
    assert s.call_tool("add", {"a": 2, "b": 3}) == "5"
    with pytest.raises(mc.McpError, match="calc.fail failed: boom"):
        s.call_tool("fail", {})
    assert mc.connect(server, "calc") is s                       # pooled, not restarted


def test_agent_tools_and_menu(server):
    ctx = Ctx(server, None)
    assert "add(a, b) required: a, b" in REGISTRY["connectors_list"].fn(ctx)
    assert REGISTRY["connector_call"].fn(ctx, "calc", "add", {"a": 40, "b": 2}).endswith("42")
    with pytest.raises(ValueError, match="Did you mean: add"):
        REGISTRY["connector_call"].fn(ctx, "calc", "addition", {})
    assert "calc: mcp_calc__add(a, b)" in mc.menu(server)
    assert {"connectors_list", "connector_call"} <= set(ToolBox.expand(["write_file"]))   # every agent has them


def test_no_servers_means_no_menu_and_a_helpful_list(cfg):
    assert mc.menu(cfg) == ""
    assert "wb mcp preset github" in REGISTRY["connectors_list"].fn(Ctx(cfg, None))


def test_http_transport_with_session_and_sse(cfg):
    seen = []
    def handler(req):
        msg = json.loads(req.content)
        seen.append((msg.get("method"), req.headers.get("mcp-session-id")))
        if "id" not in msg:
            return httpx.Response(202)
        if msg["method"] == "initialize":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "x"}}, headers={"Mcp-Session-Id": "abc"})
        body = "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"content": [{"type": "text", "text": "hi from http"}]}}) + "\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    s = mc.Server("remote", {"url": "https://mcp.example/mcp"})
    s.http = httpx.Client(transport=httpx.MockTransport(handler))
    s.spec = {"url": "https://mcp.example/mcp"}
    s.request("initialize", {}); s.notify("notifications/initialized", {})
    assert s.call_tool("hello", {}) == "hi from http"
    assert seen[0] == ("initialize", None) and seen[-1] == ("tools/call", "abc")          # session id sent after init


def test_cli_preset_add_remove(cfg, capsys):
    from workbench.cli import mcp_cli
    A = type("A", (), {})
    a = A(); a.action, a.rest, a.url, a.header = "preset", ["github", "GITHUB_TOKEN=ghp_x"], "", []
    assert mcp_cli(cfg, a) == 0 and mc.servers(cfg)["github"]["headers"]["Authorization"] == "Bearer ghp_x"
    a.action, a.rest = "add", ["notes", "--", "npx", "-y", "some-mcp"]
    a.rest = ["notes", "npx", "-y", "some-mcp"]
    assert mcp_cli(cfg, a) == 0 and mc.servers(cfg)["notes"] == {"command": "npx", "args": ["-y", "some-mcp"]}
    a.action, a.rest = "remove", ["notes"]
    mcp_cli(cfg, a)
    assert "notes" not in mc.servers(cfg)


def test_connector_tools_shown_only_when_a_connector_exists(cfg):
    tb = ToolBox(Ctx(cfg, None))
    names = lambda: {s["function"]["name"] for s in tb.schemas(["write_file"])}   # noqa: E731
    assert not {"connectors_list", "connector_call"} & names()                    # no noise for the small model
    mc.add_server(cfg, "calc", {"command": sys.executable, "args": [FAKE]})
    assert {"connectors_list", "connector_call"} <= names()


def test_web_question_answered_from_memory_gets_nudged(cfg):
    from workbench.agents.loop import run_agent
    from workbench.agents.spec import AgentStore
    from tests.conftest import FakeLLM
    spec = next(s for s in AgentStore(cfg).list_active() if s.name == "generalist")
    llm = FakeLLM(["Canberra.", "Canberra [1] (after research)."])
    text, _ = run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "Use the web: what is the capital of Australia?", model="m", system="s")
    assert text == "Canberra [1] (after research)." and len(llm.calls) == 2
    llm = FakeLLM(["Hello!"])
    assert run_agent(llm, ToolBox(Ctx(cfg, llm)), spec, "say hello", model="m", system="s")[0] == "Hello!"


def test_presets_fill_keys_and_report_what_is_missing(cfg, monkeypatch):
    monkeypatch.setattr(mc.shutil, "which", lambda c: None if c == "uvx" else f"C:/bin/{c}")
    spec, miss = mc.preset_spec("notion", cfg, {})
    assert spec["env"]["NOTION_TOKEN"] == "" and miss == ["NOTION_TOKEN"] and "why" not in spec
    spec, miss = mc.preset_spec("notion", cfg, {"NOTION_TOKEN": "ntn_1"})
    assert spec["env"]["NOTION_TOKEN"] == "ntn_1" and miss == []
    spec, miss = mc.preset_spec("github", cfg, {"GITHUB_TOKEN": "ghp_2"})
    assert spec["url"].startswith("https://api.githubcopilot.com") and spec["headers"]["Authorization"] == "Bearer ghp_2" and not miss
    spec, miss = mc.preset_spec("filesystem", cfg, {})
    assert spec["args"][-1] == str(cfg.resolve(cfg.paths.workspace)) and not miss
    spec, miss = mc.preset_spec("time", cfg, {})
    assert any("uvx" in m and "pip install uv" in m for m in miss)
    for name, p in mc.PRESETS.items():                                      # every preset is complete
        assert p.get("why") and p.get("group") in ("free", "account") and (p.get("command") or p.get("url")), name
        if p.get("key"):
            assert p.get("get"), name


def test_connector_tools_are_offered_and_called_directly(server):
    mc.catalogue(server, refresh=True)
    tb = ToolBox(Ctx(server, None))
    schemas = {s["function"]["name"]: s["function"] for s in tb.schemas(["write_file"])}
    assert "mcp_calc__add" in schemas and schemas["mcp_calc__add"]["parameters"]["required"] == ["a", "b"]
    assert tb.call("mcp_calc__add", {"a": 1, "b": 41}, ["write_file"]).endswith("42")
    assert tb.call("mcp_calc__fail", {}, []).startswith("ERROR: McpError")
    assert "no connector tool" in tb.call("mcp_calc__nope", {}, [])
    assert "mcp_calc__add(a, b)" in mc.menu(server)
    assert mc.tool_name("brave-search", "brave.web_search") == "mcp_brave_search__brave_web_search"
