import json, threading, time, urllib.request, zipfile, socket
from http.server import ThreadingHTTPServer
import pytest
from workbench import chat, dispatch as D, importers, jobs, prefs, library
from workbench.knowledge import KB
from workbench.llm import Ollama
from tests.conftest import FakeLLM


# ------------------------------------------------------------------ overlay <-> web page stay in sync
def test_model_choice_is_shared(cfg):
    prefs.save(cfg, mode="fast")
    assert prefs.load(cfg)["mode"] == "fast"
    prefs.save(cfg, mode="multi", multi=["fast", "quality", "bogus"])
    assert prefs.load(cfg) == {**prefs.load(cfg), "mode": "multi", "multi": ["fast", "quality"]}
    prefs.save(cfg, mode="nonsense")                                   # invalid values are ignored
    assert prefs.load(cfg)["mode"] == "multi"


def test_overlay_follows_web_choice(cfg):
    from workbench import overlay
    o = overlay.Overlay.__new__(overlay.Overlay)                       # no Tk in the sandbox: exercise the pref plumbing only
    o.cfg, o.prefs_file = cfg, cfg.resolve(cfg.paths.memory) / "overlay.json"
    o.prefs = o._load_prefs()
    assert o.prefs["mode"] == "auto"
    prefs.save(cfg, mode="chat")                                       # the web page picks Chat
    assert overlay.Overlay._load_prefs(o)["mode"] == "chat"
    o.prefs.update(mode="quality"); o._save_prefs()                    # the overlay picks Quality
    assert prefs.load(cfg)["mode"] == "quality"


def test_history_is_one_thread_across_surfaces(cfg, monkeypatch):
    seen = []
    monkeypatch.setattr(Ollama, "installed", lambda s: {"qwen3.5:4b", "qwen3:8b"})
    monkeypatch.setattr(Ollama, "message", lambda s, msgs, **k: seen.append(msgs) or {"content": "ok"})
    jobs.submit_done(cfg, "my client is Acme", "Noted, Acme.", via_voice=False)          # typed in the web page earlier
    time.sleep(0.01)
    D.dispatch(cfg, "what was my client?", via_voice=True, model="chat")                 # spoken in the overlay
    texts = [m["content"] for m in seen[-1]]
    assert "my client is Acme" in texts and "Noted, Acme." in texts
    prefs.save(cfg, new_chat=True)                                                       # "New chat" from either surface
    D.dispatch(cfg, "and now?", via_voice=True, model="chat")
    assert "my client is Acme" not in [m["content"] for m in seen[-1]]


def test_ui_prefs_endpoint(cfg):
    from workbench import ui
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    st = ui.State(cfg, "tok", port)
    srv = ThreadingHTTPServer(("127.0.0.1", port), ui.make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        def call(path, js=None):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(js).encode() if js is not None else None,
                                         headers={"X-WB-Token": "tok", "Content-Type": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=10).read())
        call("/api/prefs", {"mode": "fast"})
        assert call("/api/state")["prefs"]["mode"] == "fast" and prefs.load(cfg)["mode"] == "fast"
        before = call("/api/state")["session"]
        call("/api/prefs", {"new_chat": True})                    # "New chat" = a new, separate chat session
        st = call("/api/state")
        assert st["session"] != before and st["session"] in [x["id"] for x in st["sessions"]]
    finally:
        srv.shutdown()


# ------------------------------------------------------------------ ChatGPT export as a maintainable knowledge base
def _conv(cid, title, user, asst, created, updated=None, gizmo=None):
    def n(i, role, text, parent, ch):
        return {"id": i, "parent": parent, "children": ch, "message": {"author": {"role": role}, "content": {"parts": [text]}}}
    return {"id": cid, "title": title, "create_time": created, "update_time": updated or created, "current_node": "a", "gizmo_id": gizmo,
            "mapping": {"r": {"id": "r", "parent": None, "children": ["u"], "message": None}, "u": n("u", "user", user, "r", ["a"]), "a": n("a", "assistant", asst, "u", [])}}


def _zip(path, convs, name="conversations.json"):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(name, json.dumps(convs))


class Echo(FakeLLM):
    def chat(self, prompt, *, system=None, model=None, **kw):
        return "- topics: " + prompt[-30:].replace("\n", " ")


def test_second_export_adds_not_wipes(cfg, tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    _zip(a, [_conv("1", "Upwork bio", "write my upwork bio", "done", 1.7e9)])
    _zip(b, [_conv("2", "Gift card prices", "giftcard price pkr", "ok", 1.71e9)], name="conversations-001.json")
    importers.import_chatgpt(cfg, a, progress=print, digest=False)
    r = importers.import_chatgpt(cfg, b, progress=print, digest=False)
    assert r["total"] == 2 and r["new"] == 1
    assert "upwork bio" in importers.context_for(cfg, "upwork bio").lower() and "giftcard" in importers.context_for(cfg, "giftcard price").lower()


def test_newer_export_updates_only_changed(cfg, tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    _zip(a, [_conv("1", "Thesis", "panpe scale items", "v1 text", 1.7e9), _conv("2", "Other", "misc stuff", "x", 1.7e9)])
    _zip(b, [_conv("1", "Thesis", "panpe scale items", "v2 revised text", 1.7e9, updated=1.8e9), _conv("2", "Other", "misc stuff", "x", 1.7e9)])
    importers.import_chatgpt(cfg, a, digest=False)
    r = importers.import_chatgpt(cfg, b, digest=False)
    assert (r["new"], r["updated"], r["unchanged"]) == (0, 1, 1)
    kb = KB(cfg); n = kb.db.execute("select count(*) from docs where source='chatgpt:1'").fetchone()[0]; kb.close()
    assert n == 1 and "v2 revised" in importers.context_for(cfg, "panpe scale items")
    assert importers.import_chatgpt(cfg, b, digest=False)["skipped"]                   # identical zip: no-op


def test_prune_and_force(cfg, tmp_path):
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    _zip(a, [_conv("1", "Old", "alpha topic", "x", 1.7e9), _conv("2", "Keep", "beta topic", "y", 1.7e9)])
    _zip(b, [_conv("2", "Keep", "beta topic", "y", 1.7e9)])
    importers.import_chatgpt(cfg, a, digest=False)
    importers.import_chatgpt(cfg, b, digest=False, prune=True)
    assert importers.load_manifest(cfg)["chats"].keys() == {"2"} and not importers.search_chats(cfg, "alpha")


def test_digests_by_year_and_project_and_project_filter(cfg, tmp_path):
    convs = [_conv(str(i), f"Shop task {i}", f"shop repricing step {i}", "ok", 1.7e9 + i, gizmo="g-p-abc123def456ghi") for i in range(4)]
    convs += [_conv("x", "Cooking", "recipe for biryani", "ok", 1.6e9)]
    z = tmp_path / "e.zip"; _zip(z, convs)
    r = importers.import_chatgpt(cfg, z, llm=Echo(), digest=True)
    assert r["projects"] == ["g-p-abc123def456ghi"]
    kb = KB(cfg); srcs = {x[0] for x in kb.db.execute("select source from docs where source like 'chatgpt:digest:%'")}; kb.close()
    assert "chatgpt:digest:project g-p-abc123def456ghi" in srcs and any("year 2023" in s for s in srcs)
    hits = importers.search_chats(cfg, "shop repricing", project="g-p-abc")
    assert hits and all("biryani" not in h["snippet"] for h in hits)
    assert "Projects/GPTs: g-p-abc123def4" in importers.overview(cfg)
    assert importers.search_chats(cfg, "biryani", project="g-p-abc") == []


def test_search_uses_meaningful_words_first(cfg):
    kb = KB(cfg)
    kb.add("A", "what is my plan for the weekend and what is my mood", "x")
    kb.add("B", "Shop repricing bot runs every ten minutes", "y")
    kb.db.commit()
    hits = kb.search("what is my shop repricing bot", 2); kb.close()
    assert hits[0]["title"] == "B"


def test_same_file_twice_is_not_resummarised(cfg, tmp_path):
    f = tmp_path / "doc.txt"; f.write_text("para one. " * 600)
    llm = Echo()
    library.add_file(cfg, f, llm=llm, background=False)
    calls = len(llm.calls)
    r = library.add_file(cfg, f, llm=llm, background=False)
    assert r[0].get("unchanged") and len(llm.calls) == calls


def test_chatgpt_tools_registered_for_every_agent():
    from workbench.tools.base import ToolBox
    assert {"chatgpt_search", "chatgpt_overview"} <= set(ToolBox.expand(["web_search"]))
