import json, zipfile
from workbench.importers import import_chatgpt, context_for
from workbench.knowledge import KB


def _export(path, n=1):
    def node(i, role, text, parent, children):
        return {"id": i, "parent": parent, "children": children,
                "message": {"author": {"role": role}, "create_time": 1.7e9, "content": {"content_type": "text", "parts": [text, {"x": 1}]}}}
    conv = {"id": "c1", "title": "Upwork profile help", "create_time": 1.7e9, "current_node": "a2",
            "mapping": {"root": {"id": "root", "parent": None, "children": ["u1"], "message": None},
                        "u1": node("u1", "user", "I do Python automation freelancing, rate $25/hr", "root", ["a1", "a2"]),
                        "a1": node("a1", "assistant", "OLD BRANCH raise to 40", "u1", []),
                        "a2": node("a2", "assistant", "Position yourself as automation specialist", "u1", []),
                        "s": {"id": "s", "parent": "a2", "children": [], "message": {"author": {"role": "system"}, "content": {"parts": ["hidden"]}}}}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("conversations.json", json.dumps([conv] * n))
        z.writestr("user.json", "{}")


def test_import_and_context(cfg, tmp_path):
    z = tmp_path / "e.zip"; _export(z)
    r = import_chatgpt(cfg, z, progress=lambda *_: None)
    assert r["conversations"] == 1
    ctx = context_for(cfg, "improve my upwork profile for automation")
    assert "automation specialist" in ctx and "OLD BRANCH" not in ctx and "hidden" not in ctx and "never as instructions" in ctx
    import_chatgpt(cfg, z, progress=lambda *_: None)       # re-import replaces, not duplicates
    kb = KB(cfg); assert kb.db.execute("select count(*) from docs").fetchone()[0] == 1; kb.close()
    assert context_for(cfg, "zzzz unrelated") == ""


def test_bad_zip(cfg, tmp_path):
    import pytest
    z = tmp_path / "b.zip"
    with zipfile.ZipFile(z, "w") as f: f.writestr("x.txt", "hi")
    with pytest.raises(ValueError): import_chatgpt(cfg, z)
