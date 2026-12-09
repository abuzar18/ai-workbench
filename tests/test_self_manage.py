"""The assistant adds connectors and skill packs itself, from a chat request."""
import sys
import zipfile
from pathlib import Path
import httpx
import pytest
from workbench import mcp_client as mc, skillpacks, skillbook
from workbench.tools import REGISTRY, Ctx
from workbench.tools import self_manage as sm
from workbench.tools.base import ToolBox

FAKE = str(Path(__file__).with_name("fake_mcp_server.py"))


@pytest.fixture(autouse=True)
def _close():
    yield
    mc.close_all()


def test_connect_a_custom_server_by_chat_and_remove_it(cfg):
    ctx = Ctx(cfg, None)
    out = REGISTRY["connector_add"].fn(ctx, name="Calc", command=f'"{sys.executable}" {FAKE}'.replace('"', ""))
    assert "connected 'calc': 2 tools ready (add, fail)" in out
    assert "calc" in mc.servers(cfg) and "mcp_calc__add" in mc.native_tools(cfg)
    assert "removed connector 'calc'" in REGISTRY["connector_remove"].fn(ctx, "calc") and "calc" not in mc.servers(cfg)


def test_preset_with_missing_key_says_what_and_where(cfg, monkeypatch):
    monkeypatch.setattr(mc.shutil, "which", lambda c: f"C:/bin/{c}")
    out = REGISTRY["connector_add"].fn(Ctx(cfg, None), preset="Notion")
    assert "missing NOTION_TOKEN" in out and "notion.so/profile/integrations" in out and "keys=" in out
    assert "[ADDED]" in REGISTRY["connector_presets"].fn(Ctx(cfg, None)).split("notion")[1].split("\n")[0]
    with pytest.raises(ValueError, match="Presets:"):
        REGISTRY["connector_add"].fn(Ctx(cfg, None), preset="myspace")


def test_create_a_skill_pack_itself(cfg):
    out = REGISTRY["skillpack_create"].fn(Ctx(cfg, None), "Cricket Score Updates",
                                          "Give live cricket scores and match summaries for Pakistan matches when the user asks about cricket.",
                                          "# Cricket\n1. research('<teams> live score today')\n2. Answer: score, overs, who is batting, "
                                          "the source and the time seen.\nNever guess a score.")
    assert "created skill pack 'cricket-score-updates'" in out
    assert skillpacks.pick(cfg, "pakistan cricket match score batao")[0]["name"] == "cricket-score-updates"


def test_import_skills_from_a_github_link(cfg, tmp_path, monkeypatch):
    z = tmp_path / "repo.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("skills-main/skills/slide-maker/SKILL.md", "---\nname: slide-maker\ndescription: Build presentation slides from an "
                   "outline using python-pptx when the user asks for slides.\n---\n# Slides\n" + "Use python-pptx. " * 20)
        f.writestr("skills-main/skills/brand-voice/SKILL.md", "---\nname: brand-voice\ndescription: Keep writing in the company brand voice "
                   "for all marketing copy and posts.\n---\n# Voice\n" + "Be warm. " * 30)
    seen = {}
    def get(url, **k):
        seen["url"] = url
        return httpx.Response(200, content=z.read_bytes())
    monkeypatch.setattr(sm.httpx, "get", get)
    out = REGISTRY["skillpack_import"].fn(Ctx(cfg, None), "https://github.com/anthropics/skills", only="slide")
    assert "installed 1 skill pack(s)" in out and "slide-maker" in out
    assert seen["url"] == "https://codeload.github.com/anthropics/skills/zip/refs/heads/main"
    names = {p["name"] for p in skillpacks.load(cfg)}
    assert "slide-maker" in names and "brand-voice" not in names


def test_setup_requests_show_the_tools_and_skip_the_skill_builder(cfg):
    tb = ToolBox(Ctx(cfg, None))
    names = lambda t: {s["function"]["name"] for s in tb.schemas(["research", "write_file"], t)}   # noqa: E731
    assert {"connector_add", "skillpack_import"} <= names("github connect kar do, token ghp_123")
    assert {"skillpack_import"} <= names("ye skill add karo https://github.com/anthropics/skills")
    assert not {"connector_add"} & names("write a poem about rain")
    assert not skillbook.looks_like_command("github connect kar do")


def test_skillpack_read_forgives_guessed_file_names(cfg):
    out = REGISTRY["skillpack_read"].fn(Ctx(cfg, None), "youtube-seo-metadata", "reference.md")
    assert out.startswith("(no file 'reference.md'") and "# youtube-seo-metadata" in out and "ERROR" not in out
