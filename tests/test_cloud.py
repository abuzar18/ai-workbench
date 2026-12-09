"""Cloud / self-hosted models (OpenAI-compatible: Gemini, OpenAI, Groq, OpenRouter, HF, LM Studio) and the complaint fixes."""
import json
import httpx
from workbench import cloud, skills, skillbook
from workbench.llm import Ollama


def _fake_cloud(monkeypatch, replies, seen):
    def handler(req: httpx.Request):
        seen.append(json.loads(req.content or b"{}") | {"_url": str(req.url), "_auth": req.headers.get("authorization")})
        return httpx.Response(200, json={"choices": [{"message": replies.pop(0)}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})
    monkeypatch.setattr(cloud, "_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler)))


def test_off_by_default_and_needs_a_key(cfg):
    assert cloud.active(cfg) is None and cloud.route(cfg, cfg.models.main.name) is None
    cloud.save(cfg, provider="gemini")
    assert cloud.active(cfg) is None and "missing API key" in cloud.test(cfg)
    s = cloud.save(cfg, key="AIza-test-key")
    assert cloud.active(cfg) and s["base_url"].startswith("https://generativelanguage.googleapis.com") and s["model"]


def test_messages_tools_and_images_are_converted_both_ways():
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "look", "images": ["QUJD"]},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "win_look", "arguments": {"window": "spotify"}}}]},
            {"role": "tool", "tool_name": "win_look", "content": "a green button"}]
    out = cloud.to_openai(msgs)
    assert out[1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,QUJD")
    call = out[2]["tool_calls"][0]
    assert json.loads(call["function"]["arguments"]) == {"window": "spotify"} and out[3]["tool_call_id"] == call["id"]
    back = cloud.from_openai({"content": None, "tool_calls": [{"id": "c1", "function": {"name": "edit_full", "arguments": '{"input": "a.mp4"}'}}]})
    assert back["tool_calls"][0]["function"]["arguments"] == {"input": "a.mp4"} and back["content"] == ""
    assert cloud.with_user_turn([{"role": "system", "content": "x"}])[-1]["role"] == "user"


def test_every_local_call_goes_to_the_cloud_when_on(cfg, monkeypatch):
    seen = []
    _fake_cloud(monkeypatch, [{"content": "Salaam!"}, {"content": "", "tool_calls": [{"id": "1", "function": {"name": "make_short", "arguments": "{}"}}]}], seen)
    cloud.save(cfg, provider="groq", key="gsk_test", model="openai/gpt-oss-120b")
    llm = Ollama(cfg, client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, text="ollama must not be called"))))
    assert llm.chat("hi", model=cfg.models.fast.name) == "Salaam!"
    m = llm.message([{"role": "user", "content": "edit"}], model=cfg.models.main.name, tools=[{"type": "function", "function": {"name": "make_short"}}])
    assert m["tool_calls"][0]["function"]["name"] == "make_short"
    assert seen[0]["model"] == "openai/gpt-oss-120b" and seen[0]["_url"].startswith("https://api.groq.com") and seen[0]["_auth"] == "Bearer gsk_test"
    assert seen[1]["tools"]


def test_use_for_big_keeps_quick_chat_local(cfg, monkeypatch):
    seen = []
    _fake_cloud(monkeypatch, [{"content": "cloud"}], seen)
    cloud.save(cfg, provider="gemini", key="k", use_for="big")
    local = httpx.MockTransport(lambda r: httpx.Response(200, json={"message": {"role": "assistant", "content": "local"}}))
    llm = Ollama(cfg, client=httpx.Client(transport=local, base_url="http://x"))
    assert llm.chat("hi", model=cfg.models.fast.name) == "local"
    assert llm.chat("hard", model=cfg.models.main.name) == "cloud" and len(seen) == 1


def test_ollama_no_user_query_error_is_retried(cfg):
    bodies = []
    def handler(req):
        b = json.loads(req.content)
        bodies.append(b)
        if len(bodies) == 1:
            return httpx.Response(500, text='{"error":"no user query found in messages"}')
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "done"}})
    llm = Ollama(cfg, client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x"))
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}, {"role": "tool", "content": "r"}]
    assert llm.message(msgs, model="qwen3.8:27b")["content"] == "done"
    assert bodies[1]["messages"][-1]["role"] == "user"


def test_cloud_model_tool_switches_by_chat(cfg):
    from workbench.tools import REGISTRY, Ctx
    from tests.conftest import FakeLLM
    out = REGISTRY["cloud_model"].fn(Ctx(cfg, FakeLLM()), "Google")
    assert "needs an API key" in out and "aistudio" in out and cloud.settings(cfg)["provider"] == "gemini"
    assert "OFF" in REGISTRY["cloud_model"].fn(Ctx(cfg, FakeLLM()), "local") and cloud.active(cfg) is None


def test_complaints_never_get_a_canned_skill_reply(cfg):
    for t in ("nai hoa play", "liked playlist nai chali", "liked playllist is not being played", "gaana abhi bhi nahi chala"):
        assert skills.is_complaint(t) and skills.match(t) is None and not skillbook.looks_like_command(t)
    for t in ("liked songs lagao", "agla gaana", "music band karo", "volume kam karo"):
        assert not skills.is_complaint(t)
    assert skills.match("i said to play liked aong playlist") == ("liked", "")      # typo from a real chat


def test_connect_tab_api_view_and_actions(cfg, monkeypatch):
    from workbench import ui
    from workbench.tools import REGISTRY
    v = ui.connect_view(cfg)
    assert {"cloud", "connectors", "packs"} <= set(v) and "key" not in v["cloud"]
    assert any(p["name"] == "gemini" and "aistudio" in p["get"] for p in v["cloud"]["providers"])
    assert any(c["name"] == "github" and c["key"] for c in v["connectors"]) and v["packs"]
    called = []
    monkeypatch.setitem(REGISTRY, "connector_add", type("T", (), {"fn": staticmethod(lambda ctx, **k: called.append(k) or "connected github: 30 tools")})())
    assert ui.connect_action(cfg, {"action": "connector_add", "preset": "github", "keys": {"GITHUB_TOKEN": "ghp_x", "EMPTY": " "}}) == "connected github: 30 tools"
    assert called[0]["preset"] == "github" and called[0]["keys"] == {"GITHUB_TOKEN": "ghp_x"}


def test_gemini_thought_signature_survives_and_busy_model_falls_back(cfg, monkeypatch):
    seen, replies = [], [httpx.Response(503, text="high demand"),
                         httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [{"id": "c9", "function": {
                             "name": "media_key", "arguments": '{"action": "next"}'}, "extra_content": {"google": {"thought_signature": "SIG"}}}]}}]})]
    def handler(req):
        seen.append(json.loads(req.content))
        return replies.pop(0)
    monkeypatch.setattr(cloud, "_client", lambda timeout: httpx.Client(transport=httpx.MockTransport(handler)))
    cloud.save(cfg, provider="gemini", key="AQ.test", model="gemini-4-carbon")
    m = cloud.message(cfg, cloud.active(cfg), [{"role": "user", "content": "agla gaana"}])
    assert [b["model"] for b in seen] == ["gemini-4-carbon", "gemini-4-hydrogen"]                 # busy -> next-best model at once
    assert m["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "SIG"
    back = cloud.to_openai([{"role": "user", "content": "x"}, m, {"role": "tool", "content": "ok"}])
    assert back[1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "SIG"


def test_pick_best_keeps_the_strongest_model_that_answers(cfg, monkeypatch):
    def handler(req):
        m = json.loads(req.content)["model"]
        return httpx.Response(429 if m == "gemini-4-carbon" else 503 if "4-" in m else 200, json={"choices": [{"message": {"content": "OK"}}]})
    cloud.save(cfg, provider="gemini", key="AQ.k")
    assert cloud.pick_best(cfg, client=httpx.Client(transport=httpx.MockTransport(handler))) == "gemini-3.8-flash"
    assert cloud.settings(cfg)["model"] == "gemini-3.8-flash"


def test_model_list_and_loose_names(cfg):
    live = {"data": [{"id": "models/gemini-flash-latest"}, {"id": "models/gemini-flash-lite-latest"}, {"id": "models/gemini-2.5-flash-lite"},
                     {"id": "models/gemini-4-carbon"}, {"id": "models/text-embedding-004"}, {"id": "models/imagen-4"}, {"id": "models/gemini-2.5-flash-preview-tts"}]}
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=live)))
    assert cloud.models(cfg, "groq") and "openai/gpt-oss-120b" in cloud.models(cfg, "groq")      # no key yet: suggestions
    cloud.save(cfg, provider="gemini", key="AQ.k")
    ids = cloud.models(cfg, client=client)
    assert ids[0] == "gemini-4-carbon" and not any(x in " ".join(ids) for x in ("embedding", "imagen", "tts"))
    r = lambda t: cloud.resolve_model(cfg, t, client=client)
    assert r("flash lite") == "gemini-flash-lite-latest" and r("carbon") == "gemini-4-carbon" and r("1") == "gemini-4-carbon"
    assert r("gemni flsh latest") == "gemini-flash-latest" and r("auto") == ""


def test_provider_classes_and_capabilities(cfg):
    from workbench import providers
    assert providers.active(cfg) is None and providers.summary(cfg).startswith("local only")
    cloud.save(cfg, provider="gemini", key="AQ.k", model="gemini-flash-latest")
    p = providers.active(cfg)
    assert isinstance(p, providers.GeminiProvider) and p.can("video") and p.can("stt") and p.can("search") and p.model == "gemini-flash-latest"
    cloud.save(cfg, provider="groq", key="gsk")
    g = providers.active(cfg)
    assert isinstance(g, providers.GroqProvider) and g.can("chat") and not g.can("video") and g.analyse_video(None, None, 0) is None
    assert set(providers.REGISTRY) >= {"gemini", "openai", "groq", "openrouter", "huggingface", "custom"}
    assert set(providers.REGISTRY) == set(cloud.PROVIDERS)                       # every connector has its class


def test_every_provider_gets_speech_images_and_video_understanding(cfg, tmp_path, monkeypatch):
    from workbench import providers, stt_cloud, video_brain
    monkeypatch.setattr(stt_cloud, "_opus", lambda p: b"OGG")
    seen = []
    def handler(r):
        seen.append((str(r.url), r.headers.get("authorization")))
        if r.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "agla gaana lagao", "language": "urdu",
                                             "segments": [{"start": 0.0, "end": 1.4, "text": "agla gaana lagao"}]})
        if r.url.path.endswith("/images/generations"):
            import base64
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"PNG").decode()}]})
        return httpx.Response(404)
    real = httpx.post
    monkeypatch.setattr(httpx, "post", lambda url, **k: httpx.Client(transport=httpx.MockTransport(handler)).post(url, **k))
    cloud.save(cfg, provider="groq", key="gsk")
    g = providers.active(cfg)
    r = g.transcribe(tmp_path / "a.wav")
    assert r["text"] == "agla gaana lagao" and r["language"] == "ur" and r["engine"] == "groq/whisper-large-v3"
    assert seen[-1][0].startswith("https://api.groq.com/openai/v1/audio/transcriptions") and seen[-1][1] == "Bearer gsk"
    cloud.save(cfg, provider="openai", key="sk")
    o = providers.active(cfg)
    assert o.can("image") and o.image("a cat", tmp_path / "c.png").read_bytes() == b"PNG"
    assert o.transcribe(tmp_path / "a.wav")["engine"] == "openai/whisper-1"
    assert all(c.can("frames") for c in (g, o))                                          # every vision model can read frame sheets
    # frame-sheet video understanding through the normal chat call (cloud or local)
    sheets = [(tmp_path / "s1.jpg", 0.0, 16.0), (tmp_path / "s2.jpg", 16.0, 32.0)]
    for p, _, _ in sheets:
        p.write_bytes(b"JPG")
    monkeypatch.setattr(video_brain, "frame_sheets", lambda src, work, dur: sheets)
    answers = iter(['{"events": [{"start": 5, "end": 9, "kills": 1, "kill_times": [8], "label": "1k", "hype": 6}], "dead": []}',
                    '{"events": [{"start": 20, "end": 26, "kills": 2, "kill_times": [22, 25], "label": "2k", "hype": 8}], '
                    '"dead": [{"start": 26, "end": 32, "what": "round end"}]}'])
    class LLM:
        def message(self, msgs, **k):
            assert msgs[0]["images"] and "ONE PER SECOND" in msgs[0]["content"]
            return {"content": next(answers)}
    src = tmp_path / "v.mp4"
    src.write_bytes(b"x" * 10)
    info = video_brain.analyse_frames(cfg, src, tmp_path / "w", 32.0, "Valorant", llm=LLM(), model="m")
    assert [e["label"] for e in info["events"]] == ["1k", "2k"] and info["dead"][0]["what"] == "round end" and info["source"] == "frames"


def test_win_key_f_keys_and_clear_combo_error(cfg):
    from workbench.tools.background import VK, win_key
    from workbench.tools.base import Ctx
    assert VK["f6"] == 0x75 and VK["a"] == 0x41 and VK["0"] == 0x30
    try:
        win_key(Ctx(cfg, None), "chrome", "control+l")
        raise AssertionError("must refuse")
    except ValueError as e:
        assert "COMBO" in str(e) and "open_url" in str(e)
