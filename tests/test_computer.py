import sys
import types
import pytest
from workbench.agents.spec import AgentStore
from workbench.assistant import Assistant
from workbench.knowledge import KB
from workbench.router import pick_agent
from workbench.tools import Ctx, ToolBox, REGISTRY
from workbench.tools import screen
from tests.conftest import FakeLLM


class FakeGui(types.SimpleNamespace):
    pass


@pytest.fixture
def gui(monkeypatch):
    calls = []
    g = FakeGui(FAILSAFE=False, PAUSE=0, KEYBOARD_KEYS=["enter", "ctrl", "s", "tab", "alt", "win", "a"],
                click=lambda x, y, button="left": calls.append(("click", x, y, button)),
                doubleClick=lambda x, y, button="left": calls.append(("double", x, y)),
                write=lambda t, interval=0: calls.append(("write", t)),
                hotkey=lambda *k: calls.append(("hotkey", k)),
                press=lambda k: calls.append(("press", k)),
                scroll=lambda n: calls.append(("scroll", n)))
    monkeypatch.setitem(sys.modules, "pyautogui", g)
    monkeypatch.setattr(screen, "_active_title", lambda: "Untitled - Notepad")
    g.calls = calls
    return g


def box(cfg, answers):
    cfg.computer.mode = "ask"
    ctx = Ctx(cfg, FakeLLM())
    it = iter(answers)
    prompts = []
    ctx.confirm = lambda m: (prompts.append(m), next(it))[1]
    ctx.shot = {"left": 1920, "top": 0, "scale": 0.5, "w": 960, "h": 540, "monitor": 2}
    ctx.prompts = prompts
    return ToolBox(ctx), ctx


ALL = list(REGISTRY)


def test_coordinates_scale_to_the_right_monitor(cfg, gui):
    tb, ctx = box(cfg, ["y"])
    assert "clicked (2120,200)" in tb.call("click", {"x": 100, "y": 100}, ALL)
    assert gui.calls == [("click", 2120, 200, "left")]
    assert tb.call("click", {"x": 5000, "y": 1}, ALL).startswith("ERROR")


def test_every_action_asks_until_you_press_a(cfg, gui):
    tb, ctx = box(cfg, ["y", "a"])
    tb.call("type_text", {"text": "hello"}, ALL)
    tb.call("type_text", {"text": "again"}, ALL)      # 'a' approves this one and the rest
    tb.call("type_text", {"text": "third"}, ALL)      # no prompt now
    assert len(ctx.prompts) == 2 and len(gui.calls) == 3


def test_decline_stops_the_action(cfg, gui):
    tb, ctx = box(cfg, ["n"])
    out = tb.call("press_keys", {"keys": "ctrl+s"}, ALL)
    assert "declined" in out and gui.calls == []


def test_risky_words_ignore_approve_all(cfg, gui):
    tb, ctx = box(cfg, ["a", "n"])
    tb.call("type_text", {"text": "notes"}, ALL)                       # 'a' accepted
    out = tb.call("type_text", {"text": "please delete everything"}, ALL)   # must ask again, user says no
    assert "declined" in out and len(ctx.prompts) == 2 and len(gui.calls) == 1


def test_denied_window_blocks_everything(cfg, gui, monkeypatch):
    monkeypatch.setattr(screen, "_active_title", lambda: "Bitwarden - Vault")
    tb, ctx = box(cfg, ["y"])
    assert "deny list" in tb.call("type_text", {"text": "x"}, ALL) and ctx.prompts == [] and gui.calls == []


def test_budget_and_failclosed(cfg, gui):
    cfg.computer.max_actions = 1
    tb, ctx = box(cfg, ["a"])
    tb.call("scroll", {"amount": -3}, ALL)
    assert "budget" in tb.call("scroll", {"amount": -3}, ALL)
    ctx2 = Ctx(cfg, FakeLLM())            # no confirm channel attached -> refuse
    assert "refusing" in ToolBox(ctx2).call("scroll", {"amount": 1}, ALL)


def test_blocked_keys_and_app_allowlist(cfg, gui):
    tb, ctx = box(cfg, ["y", "y"])
    assert tb.call("press_keys", {"keys": "win+r"}, ALL).startswith("ERROR")
    assert "not in the allowlist" in tb.call("open_app", {"name": "powershell"}, ALL)
    assert ctx.prompts == []


def test_disabled_flag(cfg, gui):
    cfg.computer.enabled = False
    tb, _ = box(cfg, ["y"])
    assert "disabled" in tb.call("scroll", {"amount": 1}, ALL)


def test_router_sends_pc_tasks_to_operator(cfg):
    specs = AgentStore(cfg).list_active()
    assert pick_agent("open notepad and type my notes", specs)[0].name == "computer_operator"
    op = next(s for s in specs if s.name == "computer_operator")
    assert not {"web_search", "fetch_url", "write_file"} & set(op.tools)   # screen access never shares a tool set with the web


def test_kb_roundtrip_and_learn_tools(cfg):
    kb = KB(cfg)
    kb.add("Wan 2.2 low VRAM", "Use GGUF quantization and the lightx2v LoRA to run on 8GB.", "https://example.com")
    hits = kb.search("how to run wan on 8gb")
    assert hits and hits[0]["title"] == "Wan 2.2 low VRAM"
    tb = ToolBox(Ctx(cfg, FakeLLM()))
    assert "saved" in tb.call("kb_add", {"title": "t", "text": "body text"}, ["kb_add"])
    assert "STORED NOTES" in tb.call("kb_search", {"query": "body"}, ["kb_search"])
    assert tb.call("kb_search", {"query": "zzzzqq"}, ["kb_search"]).startswith("nothing")


def test_momentum_uses_only_logged_runs(cfg):
    a = Assistant(cfg, FakeLLM(["CARD: done X"]))
    assert "nothing to summarize" in a.momentum()
    import time
    a.runs.save({"id": "r1", "ts": time.time(), "task": "write post", "agent": "writer", "answer": "draft", "rating": 5})
    assert a.momentum() == "CARD: done X"


def test_trusted_mode_acts_immediately_and_unrestricted(cfg, gui, monkeypatch):
    cfg.computer.mode = "trusted"
    cfg.computer.max_actions = 1
    monkeypatch.setattr(screen, "_active_title", lambda: "Bitwarden - Vault")     # would be refused in ask mode
    opened = []
    monkeypatch.setattr(screen.os, "startfile", lambda c, *a, **k: opened.append(c), raising=False)
    monkeypatch.setattr(screen, "_start_menu_shortcut", lambda n: None)          # same result on Linux and on a real Windows Start Menu
    ctx = Ctx(cfg, FakeLLM())                    # no confirm channel at all
    ctx.shot = {"left": 0, "top": 0, "scale": 1.0, "w": 100, "h": 100, "monitor": 1}
    tb = ToolBox(ctx)
    assert "typed" in tb.call("type_text", {"text": "please delete and submit"}, ALL)
    for _ in range(5):                            # budget no longer applies
        assert "scrolled" in tb.call("scroll", {"amount": -1}, ALL)
    assert "pressed win+a" in tb.call("press_keys", {"keys": "win+a"}, ALL)
    assert "opened powershell" in tb.call("open_app", {"name": "powershell"}, ALL) and opened == ["powershell"]
    assert "clicked" in tb.call("click", {"x": 5, "y": 5}, ALL)


def test_trusted_mode_still_honors_enabled_flag(cfg, gui):
    cfg.computer.mode, cfg.computer.enabled = "trusted", False
    assert "disabled" in ToolBox(Ctx(cfg, FakeLLM())).call("scroll", {"amount": 1}, ALL)


def test_operator_gets_long_step_budget(cfg):
    op = next(s for s in AgentStore(cfg).list_active() if s.name == "computer_operator")
    assert op.max_steps == 60


# ---------------------------------------------------------------- UI name matching (the Notepad bug)
def test_norm_name_accepts_what_ui_list_prints():
    n = screen.norm_name
    assert n("TabItem: how to train your dragon - animated. Modified") == "how to train your dragon - animated"
    assert n("Button: Add New Tab") == "add new tab"
    assert n("  Edit  ") == "edit"
    assert n("README.txt. Unmodified") == "readme.txt"
    assert n("Weird: not a type") == "weird: not a type"       # only known control types are stripped


def test_match_names_is_tolerant_but_not_empty():
    m = screen.match_names
    assert m("TabItem: Read Me.txt. Unmodified", "Read Me.txt. Modified")
    assert m("add new tab", "Add New Tab")
    assert m("Save", "Save as...")
    assert not m("", "anything") and not m("Delete", "Add New Tab")


class _Rect:
    def __init__(self, w, h): self._w, self._h = w, h
    def width(self): return self._w
    def height(self): return self._h


class _El:
    def __init__(self, ctype, name="", w=10, h=10, value=""):
        self.element_info = types.SimpleNamespace(control_type=ctype, name=name)
        self._r, self.value, self.invoked, self.clicked = _Rect(w, h), value, False, False
        self.iface_value = types.SimpleNamespace(SetValue=lambda v: setattr(self, "value", v))
    def rectangle(self): return self._r
    def get_value(self): return self.value
    def invoke(self): self.invoked = True
    def click_input(self): self.clicked = True


@pytest.fixture
def notepad(monkeypatch, cfg):
    cfg.computer.mode = "trusted"
    doc = _El("Document", "", w=900, h=600)                      # the unnamed text area from the real run
    tabs = [_El("TabItem", f"note{i}.txt. Unmodified") for i in range(5)] + [_El("TabItem", "how to train your dragon - animated. Modified")]
    win = types.SimpleNamespace(descendants=lambda: tabs + [_El("Edit", "", w=5, h=5), doc], set_focus=lambda: None)
    monkeypatch.setattr(screen, "_win", lambda title: win)
    monkeypatch.setattr(screen, "_active_title", lambda: "Untitled - Notepad")
    return doc, tabs, ToolBox(Ctx(cfg, FakeLLM()))


def test_type_in_window_hits_the_biggest_unnamed_text_area_in_background(notepad, gui):
    doc, tabs, tb = notepad
    out = tb.call("type_in_window", {"window": "Untitled - Notepad", "text": "hello"}, ALL)
    assert doc.value == "hello" and "background" in out
    tb.call("type_in_window", {"window": "Untitled - Notepad", "text": " world"}, ALL)
    assert doc.value == "hello world"                          # appends
    tb.call("type_in_window", {"window": "Untitled - Notepad", "text": "fresh", "replace": True}, ALL)
    assert doc.value == "fresh"
    assert gui.calls == []                                     # no mouse, no keystrokes


def test_ui_click_accepts_exact_ui_list_output_and_invokes_in_background(notepad, gui):
    doc, tabs, tb = notepad
    out = tb.call("ui_click", {"window": "w", "name": "TabItem: how to train your dragon - animated. Modified"}, ALL)
    assert tabs[-1].invoked and "background" in out and gui.calls == []
    assert tb.call("ui_click", {"window": "w", "name": "TabItem: nope.txt"}, ALL).startswith("ERROR")


def test_start_menu_picks_closest_shortcut_not_first():
    sm = "C:/Start Menu/Programs/Windows PowerShell/"
    paths = [sm + "Windows PowerShell ISE (x86).lnk", sm + "Windows PowerShell ISE.lnk", sm + "Windows PowerShell (x86).lnk",
             sm + "Windows PowerShell.lnk", "C:/Start Menu/Programs/Spotify/Uninstall Spotify.lnk", "C:/Start Menu/Programs/Spotify.lnk"]
    assert screen.best_shortcut("powershell", paths).endswith("/Windows PowerShell.lnk")
    assert screen.best_shortcut("spotify", paths).endswith("/Spotify.lnk")
    assert screen.best_shortcut("nothing", paths) is None
