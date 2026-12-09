"""Agent tools for skill packs (Claude SKILL.md format): list them, open one (or one of its files)."""
from __future__ import annotations
from .base import register, Ctx
from .. import skillpacks


@register("skillpack_list", "List the installed skill packs (expert methods for tasks like YouTube Shorts, thumbnails, reports, emails, "
          "SEO, data analysis...) with what each is for.", {}, ())
def skillpack_list(ctx: Ctx) -> str:
    packs = skillpacks.load(ctx.cfg)
    if not packs:
        return "no skill packs installed"
    return "\n".join(f"- {p['name']}: {p['description'][:160]}" for p in packs)


@register("skillpack_read", "Open a skill pack's full instructions, or one of its files (file='reference.md'). Use when a [SKILL PACK] "
          "was cut short or you need its details.", {"name": {"type": "string"}, "file": {"type": "string"}}, ("name",))
def skillpack_read(ctx: Ctx, name: str, file: str = "") -> str:
    p = next((x for x in skillpacks.load(ctx.cfg) if x["name"] == name), None)
    if not p:
        raise ValueError(f"no skill pack '{name}'. Installed: {', '.join(x['name'] for x in skillpacks.load(ctx.cfg))}")
    if file and file != "SKILL.md":
        f = (p["dir"] / file).resolve()
        if p["dir"].resolve() in f.parents and f.is_file():
            return f.read_text(encoding="utf-8", errors="replace")[:6000]
        note = f"(no file '{file}' in this pack - files: {', '.join(p['files']) or 'none'}; here are its main instructions)\n"
    else:
        note = ""                                         # small models guess file names: give the instructions, not an error
    return f"{note}# {p['name']}\n{p['description']}\n\n{p['body'][:6000]}"
