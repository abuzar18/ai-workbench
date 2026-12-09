import os
import shutil
from pathlib import Path
import pytest

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in os.environ.get("PYTHONPATH", "").split(os.pathsep):          # child processes (job runners, stubs) find the package too
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, [_SRC, os.environ.get("PYTHONPATH", "")]))
from workbench.config import Config

REPO = Path(__file__).resolve().parents[1]


class FakeLLM:
    """Stands in for Ollama. `replies` are popped in order (dicts for message(), strings for chat())."""
    def __init__(self, replies=(), installed=("qwen3:8b", "qwen3-vl:8b", "qwen3.5:4b")):
        self.replies, self._installed, self.calls = list(replies), set(installed), []

    def message(self, messages, *, model, tools=None, think=False, json_mode=False):
        self.calls.append({"model": model, "tools": [t["function"]["name"] for t in (tools or [])]})
        r = self.replies.pop(0)
        return r if isinstance(r, dict) else {"role": "assistant", "content": r}

    def chat(self, prompt, *, system=None, model=None, images=None, think=False, json_mode=False):
        self.calls.append({"model": model, "chat": True})
        r = self.replies.pop(0)
        return r["content"] if isinstance(r, dict) else r

    def vision(self, prompt, images, **kw):
        return "a screenshot of a profile"

    def installed(self):
        return set(self._installed)


@pytest.fixture
def cfg(tmp_path):
    shutil.copytree(REPO / "agents", tmp_path / "agents", dirs_exist_ok=True)
    c = Config(root=tmp_path)
    c.router.use_llm = False        # deterministic by default; routing-by-model has its own test
    return c


import pytest as _pytest


@_pytest.fixture(autouse=True)
def _fast_permission_prompts(monkeypatch):
    monkeypatch.setenv("WB_ASK_TIMEOUT", "0.4")        # nobody answers Allow/Deny in unit tests


@pytest.fixture(autouse=True)
def _no_real_skill_model(monkeypatch):
    """Tests must never ask the real Ollama to build a skill and then act on the PC (open apps, press keys)."""
    from workbench import skillbook
    def no_llm(cfg):
        raise RuntimeError("no real model in tests")
    monkeypatch.setattr(skillbook, "_llm", no_llm)


def kill_test_browsers() -> int:
    """The agent browser stays open on purpose after shutdown() (it is shared between tasks). Tests must close the Chrome they
    started: every chrome whose profile is inside a pytest temp folder. Never touches the user's own Chrome."""
    try:
        import psutil
    except ImportError:
        import subprocess
        subprocess.run(["pkill", "-f", "pytest-of-"], check=False)
        return 0
    n = 0
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if "chrom" in (p.info["name"] or "").lower() and "pytest-of-" in " ".join(p.info["cmdline"] or []):
                p.kill()
                n += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return n


@pytest.fixture(autouse=True, scope="session")
def _close_test_browsers_at_end():
    kill_test_browsers()                      # leftovers from an interrupted earlier run block the debug port
    yield
    kill_test_browsers()


@pytest.fixture(autouse=True)
def _never_use_the_real_cloud_settings(monkeypatch, tmp_path):
    """A bare Config() points at the repo's real data/memory: with the user's Gemini key saved there, a test called Gemini.
    Tests get their own cloud.json (off unless the test switches it on)."""
    from workbench import cloud
    real = cloud._path
    repo_file = (Path(__file__).resolve().parents[1] / "data" / "memory" / "cloud.json").resolve()
    def isolated(cfg):
        p = real(cfg)
        return tmp_path / "_cloud.json" if p.resolve() == repo_file else p
    monkeypatch.setattr(cloud, "_path", isolated)


@pytest.fixture(autouse=True)
def _never_start_real_ollama(monkeypatch):
    """Tests must not launch the real Ollama app on the PC when a fake client cannot connect."""
    from workbench import services
    monkeypatch.setattr(services, "ensure_ollama", lambda cfg, *a, **k: False)
