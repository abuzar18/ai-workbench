"""Skill packs (Claude SKILL.md format): parsing, picking per task, import, tools."""
import re
import zipfile
from workbench import skillpacks
from workbench.tools import REGISTRY, Ctx
from workbench.tools.base import ToolBox


def test_builtin_packs_are_valid_and_only_name_real_tools(cfg):
    packs = skillpacks.load(cfg)
    assert len(packs) >= 15 and len({p["name"] for p in packs}) == len(packs)
    for p in packs:
        assert re.fullmatch(r"[a-z0-9-]{3,64}", p["name"]) and p["dir"].name == p["name"], p["name"]   # Claude rule: name = folder
        assert 40 <= len(p["description"]) <= 1024 and len(p["body"]) > 300
        for call in re.findall(r"`([a-z_]+)\(", p["body"]):
            assert call in REGISTRY or call.startswith("mcp_"), (p["name"], call)


def test_right_pack_for_the_task(cfg):
    cases = {"is video ka short banao best moment dhoondo": "youtube-shorts-editing", "thumbnail banao for my valorant video": "thumbnail-design",
             "write title description and tags for my youtube video": "youtube-seo-metadata", "is video ko urdu mein dub karo": "video-dubbing",
             "best laptop under 150000 in Pakistan compare": "product-comparison", "client ko follow up email likho": "email-writing",
             "is lecture ke notes banao": "meeting-notes-summary", "mera PC slow hai aur awaz nahi aa rahi": "windows-pc-troubleshooting",
             "make a Word file CV for me": "document-builder", "fix this bug, error aa raha hai": "code-review",
             "is reaction video mein reactor ki jagah mujhe lagao": "reaction-video-editing",
             "replace the reactor with my avatar, not on the side": "reaction-video-editing"}
    for task, want in cases.items():
        got = [p["name"] for p in skillpacks.pick(cfg, task)]
        assert got and got[0] == want, (task, got)
    assert skillpacks.pick(cfg, "hello how are you") == []


def test_brief_is_trimmed_and_points_to_the_full_pack(cfg):
    b = skillpacks.brief_for(cfg, "edit this video into a youtube short", budget=600)
    assert b.startswith("[SKILL PACK: youtube-shorts-editing]") and "skillpack_read('youtube-shorts-editing')" in b
    assert len(b) < 1400


def test_import_claude_skills_from_zip_and_override(cfg, tmp_path):
    src = tmp_path / "repo-main" / "skills" / "pdf-tricks"
    src.mkdir(parents=True)
    (src / "SKILL.md").write_text("---\nname: pdf-tricks\ndescription: Merge, split and rotate PDF files with pypdf when the user asks.\n---\n# PDF\n"
                                  + "Use pypdf. " * 40, encoding="utf-8")
    (src / "reference.md").write_text("PdfWriter.add_page(page)", encoding="utf-8")
    (tmp_path / "repo-main" / "README.md").write_text("not a skill")
    z = tmp_path / "skills.zip"
    with zipfile.ZipFile(z, "w") as f:
        for p in (tmp_path / "repo-main").rglob("*"):
            f.write(p, p.relative_to(tmp_path))
    assert skillpacks.import_from(cfg, str(z)) == ["pdf-tricks"]
    p = next(x for x in skillpacks.load(cfg) if x["name"] == "pdf-tricks")
    assert not p["builtin"] and p["files"] == ["reference.md"]
    assert skillpacks.pick(cfg, "merge these pdf files")[0]["name"] == "pdf-tricks"
    ctx = Ctx(cfg, None)
    assert "PdfWriter" in REGISTRY["skillpack_read"].fn(ctx, "pdf-tricks", "reference.md")
    assert "pdf-tricks" in REGISTRY["skillpack_list"].fn(ctx)
    assert "skillpack_read" in ToolBox.expand(["write_file"])
    assert skillpacks.remove(cfg, "pdf-tricks") and not any(x["name"] == "pdf-tricks" for x in skillpacks.load(cfg))


def test_reaction_pack_says_replace_not_side_and_has_the_prompt_library(cfg):
    p = {x["name"]: x for x in skillpacks.load(cfg)}["reaction-video-editing"]
    assert "prompts.md" in p["files"] and "side" in p["body"] and "replace_reactor(input)" in p["body"]
    lib = (p["dir"] / "prompts.md").read_text(encoding="utf-8")
    assert "Prompt 1: replace the reactor" in lib and "partially hidden" in lib and "1080x1920" in lib
    b = skillpacks.brief_for(cfg, "is reaction video mein reactor ki jagah mujhe lagao")
    assert b.startswith("[SKILL PACK: reaction-video-editing]")
    got = [x["name"] for x in skillpacks.pick(cfg, "reaction video ka commentary script likho")]
    assert "commentary-script" in got, got
