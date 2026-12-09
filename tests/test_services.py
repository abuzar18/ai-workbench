"""The app starts Ollama itself: a closed Ollama app must never fail a task with 'not running'."""
import httpx
from workbench import services
from workbench.services import ensure_ollama as REAL_ENSURE      # captured before conftest's guard replaces the attribute
from workbench.llm import Ollama


def test_ensure_starts_ollama_once_and_waits(cfg, monkeypatch):
    state = {"up": False, "launched": 0}
    monkeypatch.setattr(services, "ollama_exe", lambda: services.Path("C:/x/ollama app.exe"))
    monkeypatch.setattr(services.time, "sleep", lambda s: state.update(up=True))         # comes up after the first wait
    def popen(args, **k):
        state["launched"] += 1
        assert args[0].endswith("ollama app.exe") and len(args) == 1                       # the tray app, not 'serve'
        assert k["env"]["OLLAMA_FLASH_ATTENTION"] == "1" or k["env"]["OLLAMA_FLASH_ATTENTION"]
    assert REAL_ENSURE(cfg, wait=5, popen=popen, up=lambda c: state["up"]) and state["launched"] == 1
    assert REAL_ENSURE(cfg, wait=5, popen=popen, up=lambda c: True) and state["launched"] == 1   # already up: no second start


def test_not_installed_returns_false(cfg, monkeypatch):
    monkeypatch.setattr(services, "ollama_exe", lambda: None)
    assert REAL_ENSURE(cfg, wait=0.1, up=lambda c: False) is False


def test_llm_call_starts_ollama_and_retries(cfg, monkeypatch):
    calls = {"n": 0}
    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("refused")                         # Ollama app closed
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "hi"}})
    started = []
    monkeypatch.setattr(services, "ensure_ollama", lambda c, *a, **k: started.append(1) or True)
    o = Ollama(cfg, httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x"))
    assert o.chat("hello", model="m") == "hi" and started == [1] and calls["n"] == 2
    calls["n"] = 0
    def tags(req):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("refused")                         # the WinError 10061 the user saw came from here
        return httpx.Response(200, json={"models": [{"name": "qwen3.5:4b"}]})
    o = Ollama(cfg, httpx.Client(transport=httpx.MockTransport(tags), base_url="http://x"))
    assert o.installed() == {"qwen3.5:4b"}
