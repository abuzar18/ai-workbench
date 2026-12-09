"""Regression tests for the failure modes found in the deep review."""
import json
from workbench import voice
from workbench.agents.loop import inline_calls
from workbench.agents.spec import AgentStore
from workbench.assistant import Assistant
from workbench.router import pick_agent
from workbench.tools import Ctx, ToolBox, REGISTRY
from tests.conftest import FakeLLM


def test_whole_word_triggers_no_false_matches(cfg):
    specs = AgentStore(cfg).list_active()
    assert pick_agent("please decode this base64 string", specs)[0].name == "generalist"      # not 'code'
    assert pick_agent("what is a shortcut for copy", specs)[0].name == "generalist"           # not 'short'
    assert pick_agent("fix the python bug", specs)[0].name == "coder"
    assert pick_agent("edit these shorts", specs)[0].name == "shorts_editor"                  # plural still matches


def test_unmatched_task_in_any_language_is_routed_by_the_model(cfg):
    cfg.router.use_llm = True
    # Urdu: "mera upwork profile behtar karo" written in Urdu script -> no keyword hit -> model picks
    llm = FakeLLM([json.dumps({"agent": "upwork_coach"}), "theek hai"])
    r = Assistant(cfg, llm).ask("میرا پروفائل بہتر کرو", lang="ur")
    assert r.agent == "upwork_coach" and r.lang == "ur"
    assert llm.calls[0].get("chat")                      # the routing call
    # model says none -> generalist
    llm2 = FakeLLM([json.dumps({"agent": "none"}), "ok"])
    assert Assistant(cfg, llm2).ask("xyz qqq").agent == "generalist"


def test_reply_language_and_voice_hints_reach_the_system_prompt(cfg):
    seen = {}
    class Spy(FakeLLM):
        def message(self, messages, **kw):
            seen["system"] = messages[0]["content"]; return super().message(messages, **kw)
    r = Assistant(cfg, Spy(["جی"])).ask("hello there", lang="ur", via_voice=True)
    assert "speaking Urdu" in seen["system"] and "[VOICE]" in seen["system"] and "Choose the response FORM" in seen["system"]
    assert r.spoken == "جی"


def test_to_speakable_strips_markdown_code_urls_and_cuts_at_sentence():
    md = "# Title\n- item one\n```python\nprint(1)\n```\nSee https://x.com/a now. **Bold** claim. " + "More words here. " * 60
    t = voice.to_speakable(md, 120)
    assert "```" not in t and "http" not in t and "#" not in t and "**" not in t and "print" not in t
    assert len(t) <= 120 and t.endswith(".")
    assert voice.to_speakable("یہ ایک جملہ ہے۔ دوسرا جملہ بہت لمبا ہے " * 30, 80).strip() != ""


def test_lang_names():
    assert voice.lang_name("ur") == "Urdu" and voice.lang_name("pa-PK") == "Punjabi" and voice.lang_name(None) is None


def test_inline_tool_call_fallback_and_empty_reply_nudge(cfg):
    txt = 'sure <tool_call>{"name": "list_files", "arguments": {}}</tool_call>'
    assert inline_calls(txt)[0]["function"]["name"] == "list_files" and inline_calls("no call") == []
    llm = FakeLLM(["", "final answer after nudge"])                   # first reply empty
    assert Assistant(cfg, llm).ask("hello there", agent="generalist").answer == "final answer after nudge"


def test_custom_wildcard_expands_to_registered_custom_tools():
    from workbench.tools.base import Tool
    REGISTRY["custom_demo"] = Tool("custom_demo", "d", {"type": "object", "properties": {}}, lambda ctx: "x")
    try:
        assert ToolBox.expand(["read_file", "custom:*"])[:2] == ["read_file", "custom_demo"]      # then the screen-reading tools every agent has
    finally:
        REGISTRY.pop("custom_demo")


def test_ollama_errors_are_actionable():
    import httpx
    from workbench.config import Config
    from workbench.llm import Ollama
    def boom(req): raise httpx.ConnectError("refused")
    o = Ollama(Config(), httpx.Client(transport=httpx.MockTransport(boom), base_url="http://x"))
    try:
        o.message([{"role": "user", "content": "x"}], model="m")
    except RuntimeError as e:
        assert "not running" in str(e)
    o2 = Ollama(Config(), httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404, text="nope")), base_url="http://x"))
    try:
        o2.message([{"role": "user", "content": "x"}], model="qwen3:8b")
    except RuntimeError as e:
        assert "ollama pull qwen3:8b" in str(e)
    calls = []
    def think_picky(req):
        body = json.loads(req.read()); calls.append("think" in body)
        return httpx.Response(400, text="does not support thinking") if "think" in body else httpx.Response(200, json={"message": {"content": "ok"}})
    o3 = Ollama(Config(), httpx.Client(transport=httpx.MockTransport(think_picky), base_url="http://x"))
    assert o3.message([{"role": "user", "content": "x"}], model="m")["content"] == "ok" and calls == [True, False]
    sizes = []
    def spy(req):
        sizes.append(json.loads(req.read())["options"]["num_ctx"]); return httpx.Response(200, json={"message": {"content": "k"}})
    o4 = Ollama(Config(), httpx.Client(transport=httpx.MockTransport(spy), base_url="http://x"))
    import tempfile, pathlib
    img = pathlib.Path(tempfile.mkdtemp()) / "a.png"; img.write_bytes(b"x")
    o4.chat("hi"); o4.vision("look", [img])
    assert sizes == [Config().ollama.num_ctx] * 2   # one size for every call: no model reloads
