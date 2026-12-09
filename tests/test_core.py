import httpx, pytest
from workbench.config import Config
from workbench.llm import Ollama
from workbench.gpu import gpu
from workbench.workflows.shorts_intake import Intake, validate, source_ratio_ok


def fake_ollama(unloaded):
    def handler(req: httpx.Request):
        if req.url.path == "/api/ps":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        if req.url.path == "/api/generate":
            unloaded.append(req.read()); return httpx.Response(200, json={})
        if req.url.path == "/api/chat":
            return httpx.Response(200, json={"message": {"content": "hi"}})
        return httpx.Response(404)
    return Ollama(Config(), httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x"))


def test_chat():
    assert fake_ollama([]).chat("yo") == "hi"


def test_gpu_unloads_for_comfy_not_for_ollama():
    u = []; llm = fake_ollama(u)
    with gpu("ollama", llm): pass
    assert u == []
    with gpu("comfyui", llm): pass
    assert len(u) == 1


def test_license_gate():
    with pytest.raises(ValueError):
        validate(Intake("a.mp4", "", "tech"), Config())
    validate(Intake("a.mp4", "I own this clip", "tech"), Config())


def test_ratio():
    assert source_ratio_ok(10, 35, Config())
    assert not source_ratio_ok(30, 15, Config())
