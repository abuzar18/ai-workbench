import os
import pytest
from workbench.globalize import globalize, _is_link


@pytest.fixture(autouse=True)
def _isolated_pointer(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))


def _mk(root, files):
    for rel, txt in files.items():
        p = root / "data" / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(txt)


def test_first_folder_moves_data_and_links(tmp_path):
    root, g = tmp_path / "v1", tmp_path / "global" / "data"
    _mk(root, {"models/kokoro.onnx": "M", "memory/kb.sqlite": "K"})
    r = globalize(root, g, say=lambda *_: None)
    assert r["status"] == "linked" and sorted(r["moved"]) == ["memory", "models"]
    assert (g / "models" / "kokoro.onnx").read_text() == "M"
    assert (root / "data" / "models" / "kokoro.onnx").read_text() == "M"          # still reachable through the link
    assert _is_link(root / "data")


def test_new_version_reuses_global_and_sets_aside_conflicts(tmp_path):
    g = tmp_path / "global" / "data"
    v1, v2 = tmp_path / "v1", tmp_path / "v2"
    _mk(v1, {"models/a": "old-global"}); globalize(v1, g, say=lambda *_: None)
    _mk(v2, {"models/a": "fresh-download", "workspace/x": "new"})                   # new unzip with its own data
    r = globalize(v2, g, say=lambda *_: None)
    assert r["moved"] == ["workspace"] and r["kept"] == ["models"]
    assert (g / "models" / "a").read_text() == "old-global"                         # global copy never overwritten
    assert (v2 / "data" / "workspace" / "x").read_text() == "new"
    assert any(p.name.startswith("data.leftover-") for p in v2.iterdir())            # nothing deleted


def test_no_data_folder_and_repeat_run(tmp_path):
    root, g = tmp_path / "v", tmp_path / "g" / "data"
    root.mkdir()
    assert globalize(root, g, say=lambda *_: None)["status"] == "linked"
    assert globalize(root, g, say=lambda *_: None)["status"] == "already"


def test_auto_runs_once_and_never_raises(tmp_path, monkeypatch):
    from workbench import globalize as G
    monkeypatch.setenv("WB_HOME", str(tmp_path / "home"))
    root = tmp_path / "v"; _mk(root, {"models/m": "M"})
    G.auto(root)
    assert _is_link(root / "data") and (tmp_path / "home" / "data" / "models" / "m").read_text() == "M"
    G.auto(root)                                                                     # second start: nothing to do
    monkeypatch.setenv("WB_NO_GLOBAL", "1")
    other = tmp_path / "w"; _mk(other, {"a": "1"}); G.auto(other)
    assert not _is_link(other / "data")                                        # opt-out respected


def test_failed_move_restores_data(tmp_path, monkeypatch):
    from workbench import globalize as G
    g, root = tmp_path / "g" / "data", tmp_path / "v"
    (g).mkdir(parents=True); (g / "keep").write_text("x")                           # forces the merge path
    _mk(root, {"a": "1", "b": "2"})
    import shutil
    monkeypatch.setattr(shutil, "move", lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    import pytest
    with pytest.raises(OSError):
        G.globalize(root, g, say=lambda *_: None)
    assert (root / "data" / "a").exists() and not (root / "data.moving").exists()   # install still has its data
