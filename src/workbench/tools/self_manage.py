"""The assistant manages its own connectors and skill packs from a chat request - no command line, no coding:
"github connect kar do, token ghp_...", "brave search add karo", "ye skill add karo: <github link>", "ek skill bana do jo ...".

connector_add uses the researched presets (mcp_client.PRESETS) or any npx/uvx command or MCP URL, saves it, starts it once and
reports its tools (or exactly what is missing: a key and where to get it, or a program to install). skillpack_import takes a
local folder/.zip or a GitHub link (repo, branch or folder: the repo zip is downloaded and every SKILL.md inside is installed).
skillpack_create writes a NEW pack from instructions (self-enhancement: a method that worked becomes a reusable pack)."""
from __future__ import annotations
import os
import re
import tempfile
from pathlib import Path
import httpx
from .base import register, Ctx
from .. import mcp_client as mc, skillpacks


@register("connector_presets", "List the ready-made connectors the user can add (GitHub, Gmail, Notion, Slack, YouTube, Brave Search, "
          "ElevenLabs, Playwright...): what each does and which key it needs.", {}, ())
def connector_presets(ctx: Ctx) -> str:
    have = mc.servers(ctx.cfg)
    out = []
    for name, p in mc.PRESETS.items():
        key = f" | needs {p['key']} (get it: {p['get']})" if p.get("key") else ""
        out.append(f"- {name}{' [ADDED]' if name in have else ''}: {p['why']}{key}{' | needs ' + p['needs'] if p.get('needs') else ''}")
    return "\n".join(out)


@register("connector_add", "Connect a service (MCP connector) for the user. preset: a name from connector_presets (github, notion, gmail, "
          "slack, brave-search, youtube, elevenlabs, playwright, filesystem, memory, context7...). keys: the user's tokens, e.g. "
          "{'GITHUB_TOKEN': 'ghp_...'}. Or a custom server: name + command (e.g. 'npx -y some-mcp-server') or url. It starts the "
          "connector once and returns its tools, or exactly what is still missing.",
          {"preset": {"type": "string"}, "keys": {"type": "object"}, "name": {"type": "string"}, "command": {"type": "string"},
           "url": {"type": "string"}}, ())
def connector_add(ctx: Ctx, preset: str = "", keys=None, name: str = "", command: str = "", url: str = "") -> str:
    keys = {str(k).strip(): str(v).strip() for k, v in (keys or {}).items()} if isinstance(keys, dict) else {}
    preset = (preset or "").strip().lower().replace(" ", "-")
    if preset and preset not in mc.PRESETS:
        close = [p for p in mc.PRESETS if preset in p or p in preset]
        if len(close) == 1:
            preset = close[0]
        else:
            raise ValueError(f"no preset '{preset}'. Presets: {', '.join(mc.PRESETS)}. Or give name + command/url for any MCP server.")
    if preset:
        server = preset
        spec, missing = mc.preset_spec(preset, ctx.cfg, keys)
    elif command or url:
        server = re.sub(r"[^a-z0-9-]", "-", (name or "custom").lower()).strip("-") or "custom"
        spec = {"url": url, "headers": {"Authorization": f"Bearer {keys[next(iter(keys))]}"} if keys else {}} if url else \
               {"command": command.split()[0], "args": command.split()[1:], "env": keys}
        missing = []
    else:
        raise ValueError("give a preset (see connector_presets) or a custom command/url")
    mc.add_server(ctx.cfg, server, spec)
    if missing:
        p = mc.PRESETS.get(preset, {})
        return (f"saved connector '{server}' but it cannot start yet: missing {', '.join(missing)}"
                + (f". Get it here: {p['get']}" if p.get("get") else "") + (f". Needs: {p['needs']}" if p.get("needs") else "")
                + f". Ask the user for it, then call connector_add(preset='{server}', keys={{...}}) again.")
    tools = mc.catalogue(ctx.cfg, refresh=True).get(server, [])
    err = [t["description"] for t in tools if t["name"] == "_error"]
    if err:
        return f"saved connector '{server}' but starting it failed: {err[0]}. Check the key/command; connector_remove('{server}') to undo."
    return (f"connected '{server}': {len(tools)} tools ready ({', '.join(t['name'] for t in tools[:12])}). The user can now ask for it "
            "by name in any task.")


@register("connector_remove", "Remove a connector the user added.", {"name": {"type": "string"}}, ("name",))
def connector_remove(ctx: Ctx, name: str) -> str:
    ok = mc.remove_server(ctx.cfg, name)
    mc.catalogue(ctx.cfg)                              # drops it from the cached catalogue
    return f"removed connector '{name}'" if ok else f"no connector '{name}' (added ones: {', '.join(mc.servers(ctx.cfg)) or 'none'})"


GH = re.compile(r"https?://github\.com/([\w.-]+)/([\w.-]+)(?:/(?:tree|blob)/([\w.-]+)(/[^\s?#]*)?)?")


def _download_github(url: str) -> Path:
    """A GitHub repo/branch/folder link -> the repo zip in a temp file (codeload, public repos)."""
    m = GH.match(url.strip())
    if not m:
        raise ValueError("give a github.com link to a repo or folder with SKILL.md files, or a local folder/.zip")
    owner, repo, branch = m.group(1), m.group(2).removesuffix(".git"), m.group(3)
    for b in ([branch] if branch else ["main", "master"]):
        r = httpx.get(f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{b}", follow_redirects=True, timeout=120)
        if r.status_code == 200 and len(r.content) < 80_000_000:
            fd, name = tempfile.mkstemp(suffix=".zip")
            os.close(fd)                                   # Windows: an open handle would block reading/deleting it
            f = Path(name)
            f.write_bytes(r.content)
            return f
    raise RuntimeError(f"could not download {owner}/{repo} (private, renamed, or no main/master branch?)")


@register("skillpack_import", "Install skill packs (Claude SKILL.md format) for the user from a GitHub link (repo or folder, e.g. "
          "https://github.com/anthropics/skills) or a local folder/.zip. only: install just the packs whose name contains this word.",
          {"source": {"type": "string"}, "only": {"type": "string"}}, ("source",))
def skillpack_import(ctx: Ctx, source: str, only: str = "") -> str:
    src = source.strip()
    tmp = None
    if src.startswith("http"):
        tmp = _download_github(src)
        path = str(tmp)
    else:
        p = Path(src) if Path(src).is_absolute() else ctx.safe_path(src)
        path = str(p)
    try:
        before = {p["name"] for p in skillpacks.load(ctx.cfg)}
        added = skillpacks.import_from(ctx.cfg, path)
        if only:
            for n in [a for a in added if only.lower() not in a]:
                skillpacks.remove(ctx.cfg, n)
            added = [a for a in added if only.lower() in a]
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
    if not added:
        return "no SKILL.md packs found there" + (f" matching '{only}'" if only else "")
    new = [a for a in added if a not in before]
    return f"installed {len(added)} skill pack(s) ({len(new)} new): {', '.join(added[:30])}. They are used automatically for matching tasks."


@register("skillpack_create", "Create a NEW skill pack (self-enhancement): a reusable expert method the assistant will follow for a kind "
          "of task from now on. name: lowercase-with-dashes; description: WHAT it does and WHEN to use it (the words people will say); "
          "instructions: the method in markdown (steps with the exact tools to call, quality rules, what never to do).",
          {"name": {"type": "string"}, "description": {"type": "string"}, "instructions": {"type": "string"}},
          ("name", "description", "instructions"))
def skillpack_create(ctx: Ctx, name: str, description: str, instructions: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:64]
    if len(slug) < 3:
        raise ValueError("name too short")
    if len(description.strip()) < 30 or len(instructions.strip()) < 80:
        raise ValueError("write a fuller description (what + when, 30+ chars) and instructions (steps + rules, 80+ chars)")
    d = skillpacks.user_dir(ctx.cfg) / slug
    d.mkdir(parents=True, exist_ok=True)
    desc = description.strip().replace("\n", " ")[:1024]
    (d / "SKILL.md").write_text(f"---\nname: {slug}\ndescription: {desc}\n---\n{instructions.strip()}\n", encoding="utf-8")
    if not any(p["name"] == slug for p in skillpacks.load(ctx.cfg)):
        raise RuntimeError("the pack did not load (check the name/description)")
    return f"created skill pack '{slug}'. It is used automatically when a task matches: {desc[:120]}"


@register("cloud_model", "Switch the assistant's brain to a cloud or self-hosted model, or back to local. provider: gemini | openai | groq | "
          "openrouter | huggingface | custom | local (= off). key: the user's API key. model: optional, the user's words are fine "
          "('flash lite', 'gemini 4 carbon'); empty = best that works. To switch only the model, call it again with the same provider. use_for: 'all' "
          "(every task) or 'big' (only hard tasks/team; quick chat stays local). Tools still run on this PC.",
          {"provider": {"type": "string"}, "key": {"type": "string"}, "model": {"type": "string"}, "use_for": {"type": "string"},
           "url": {"type": "string"}}, ("provider",))
def cloud_model(ctx: Ctx, provider: str, key: str = "", model: str = "", use_for: str = "", url: str = "") -> str:
    from .. import cloud
    p = provider.lower().strip().replace(" ", "")
    p = {"google": "gemini", "chatgpt": "openai", "gpt": "openai", "hf": "huggingface", "lmstudio": "custom", "vllm": "custom",
         "off": "local", "ollama": "local"}.get(p, p)
    if p == "local":
        cloud.save(ctx.cfg, enabled=False)
        return "cloud switched OFF: every task uses the local Ollama models again."
    if p not in cloud.PROVIDERS:
        return f"ERROR: unknown provider '{provider}'. Choose: {', '.join(cloud.PROVIDERS)} or local"
    cloud.save(ctx.cfg, provider=p, enabled=True, key=key or None, base_url=url or None,
               use_for=use_for if use_for in ("all", "big") else None)
    if model:                                             # 'gemini 4 carbon' / 'flash lite' / '2' -> the real id
        model = cloud.resolve_model(ctx.cfg, model) or ""
        if model:
            cloud.save(ctx.cfg, model=model)
    if not cloud.active(ctx.cfg):
        return f"saved {p}, but it needs an API key. Ask the user for it (get it at {cloud.PROVIDERS[p][3]}), then call cloud_model again with key=..."
    try:
        best = "" if model else cloud.pick_best(ctx.cfg)
        res = cloud.test(ctx.cfg)
        cloud.free_gpu(ctx.cfg)
        return "cloud ON. " + (f"Best model for this key: {best}. " if best else "") + res + ". From the next task on, the assistant thinks with this model; tools still run on this PC."
    except Exception as e:
        return f"saved {p}, but the test call failed: {e}"


@register("video_engine", "Connect a HOSTED video engine for real action clips in stories/movies (fal.ai: Seedance, Kling, Veo, Wan... "
          "one key). key: the user's fal key. model: seedance-2.0 (default, strong action), seedance-2.5, kling-3, or any fal model id. "
          "audio: true = the model also makes sound. off=true switches it off.",
          {"key": {"type": "string"}, "model": {"type": "string"}, "audio": {"type": "boolean"}, "off": {"type": "boolean"}}, ())
def video_engine(ctx: Ctx, key: str = "", model: str = "", audio: bool | None = None, off: bool = False) -> str:
    from .. import videogen
    if off:
        videogen.save_engine(ctx.cfg, enabled=False)
        return "video engine OFF: story shots use Gemini Omni / local Wan / camera moves again."
    e = videogen.save_engine(ctx.cfg, service="fal", key=key.strip() or None, model=model.strip() or None, audio=audio, enabled=True)
    if not e:
        return ("needs a fal.ai key: the user gets it at https://fal.ai/dashboard/keys (pay per second of video; Seedance 2.0 ~$0.30/s "
                "at 720p). Ask for it, then call video_engine(key=...).")
    return (f"video engine ON: {e['model']} via fal.ai. Every story/movie shot is now a real 5-10 s action clip "
            "(about $1.5-3 per shot). Presets: " + ", ".join(videogen.VIDEO_PRESETS))
