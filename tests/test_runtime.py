import sys
from pathlib import Path
from workbench import runtime, entry


def test_source_mode_commands():
    assert not runtime.frozen()
    assert runtime.spawn_cmd("--job", "x")[1:] == ["-m", "workbench.jobrun", "x"]
    assert runtime.spawn_cmd("--say", "hi")[1:] == ["-m", "workbench.cli", "say", "hi"]
    assert runtime.spawn_cmd("--custom-run", "t.py")[-2].endswith("custom_runner.py")


def test_frozen_commands_relaunch_the_exe(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert runtime.spawn_cmd("--job", "x") == [sys.executable, "--job", "x"]
    assert runtime.spawn_cmd("--custom-run", "t.py") == [sys.executable, "--custom-run", "t.py"]


def test_first_run_copies_defaults_and_never_overwrites(tmp_path, monkeypatch):
    res, root = tmp_path / "res", tmp_path / "app"
    (res / "agents" / "active").mkdir(parents=True)
    (res / "agents" / "active" / "a.yaml").write_text("default")
    (res / "config.yaml").write_text("default")
    root.mkdir()
    (root / "config.yaml").write_text("mine")                       # user-edited
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(runtime, "resource_dir", lambda: res)
    runtime.first_run(root)
    assert (root / "config.yaml").read_text() == "mine"
    assert (root / "agents" / "active" / "a.yaml").read_text() == "default"
    (root / "agents" / "active" / "a.yaml").write_text("edited")
    runtime.first_run(root)
    assert (root / "agents" / "active" / "a.yaml").read_text() == "edited"
    assert (root / "data").is_dir()


def test_app_root_falls_back_when_exe_folder_is_read_only(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "ro" / "Workbench.exe"))
    monkeypatch.setattr(runtime, "_writable", lambda d: False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    assert runtime.app_root() == tmp_path / "local" / "Workbench"


def test_windowed_exe_without_console_does_not_crash(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    entry._fix_streams(tmp_path)
    print("hello")                                                  # would raise on None
    assert (tmp_path / "data" / "workbench.log").exists()


def test_custom_tool_runs_through_spawn_cmd(cfg):
    from workbench.tools import custom
    d = custom.tools_dir(cfg); d.mkdir(parents=True, exist_ok=True)
    (d / "t.py").write_text("def run(**k):\n    return 'ok'\n")
    assert "ok" in custom.run_custom(cfg, "t", {}, 30, cfg.root)
