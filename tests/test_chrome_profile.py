import json
from workbench import chrome_profile as cp


def _fake_chrome(tmp_path):
    root = tmp_path / "User Data"
    (root / "Profile 1" / "Network").mkdir(parents=True)
    (root / "Profile 1" / "Network" / "Cookies").write_bytes(b"cookies")
    (root / "Profile 1" / "Login Data").write_bytes(b"logins")
    (root / "Profile 1" / "Local Storage" / "leveldb").mkdir(parents=True)
    (root / "Profile 1" / "Local Storage" / "leveldb" / "000.ldb").write_bytes(b"ls")
    (root / "Local State").write_text(json.dumps({"profile": {"last_used": "Profile 1", "info_cache": {
        "Default": {"name": "Person 1"}, "Profile 1": {"name": "Abuzar", "user_name": "a@b.c"}}}}))
    return root


def test_list_and_clone_last_used_profile(cfg, tmp_path, monkeypatch):
    root = _fake_chrome(tmp_path)
    monkeypatch.setattr(cp, "chrome_running", lambda: False)
    assert [p["name"] for p in cp.list_profiles(root)] == ["Person 1", "Abuzar"]
    dst = tmp_path / "agent"
    msg = cp.clone(cfg, root=root, agent_profile=dst)
    assert "Copied" in msg and "WARNING" not in msg
    assert (dst / "Default" / "Network" / "Cookies").read_bytes() == b"cookies"
    assert (dst / "Default" / "Local Storage" / "leveldb" / "000.ldb").exists() and (dst / "Local State").exists()
    assert (root / "Profile 1" / "Login Data").read_bytes() == b"logins"            # the original is untouched


def test_clone_refuses_while_chrome_runs_and_unknown_profile(cfg, tmp_path, monkeypatch):
    root = _fake_chrome(tmp_path)
    monkeypatch.setattr(cp, "chrome_running", lambda: True)
    assert "Close Chrome" in cp.clone(cfg, root=root, agent_profile=tmp_path / "a")
    assert "not found" in cp.clone(cfg, profile="Nope", root=root, agent_profile=tmp_path / "a")
