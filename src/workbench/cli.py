"""wb: ask / chat / voice / agents / feedback / doctor"""
from __future__ import annotations
import argparse
import shutil
import os
import sys
from .assistant import Assistant
from .config import load_config


def _confirm(msg: str) -> str:
    print(f"\n  ! ACTION: {msg}")
    try:
        return input("  allow? [y]es once / [a]ll for this task / [n]o > ").strip().lower() or "n"
    except EOFError:
        return "n"


def _show_step(s: dict) -> None:
    arg = ", ".join(f"{k}={str(v)[:50]}" for k, v in (s["args"] or {}).items())
    print(f"  · {s['tool']}({arg})")


def _speak_run(cfg, r) -> None:
    from .voice import lang_name, speak, voice_available
    if not voice_available(r.lang):
        print(f"(no installed system voice for {lang_name(r.lang)}; the web UI can read it aloud with your browser's voices: wb ui)")
        return
    speak(cfg, r.spoken or r.answer)


def _print_run(r, speak_cfg=None) -> None:
    print(f"\n[{r.agent} | {r.model} | {r.reason}]\n")
    print(r.answer)
    if r.lint_left:
        print("\n(style notes still open: " + "; ".join(r.lint_left) + ")")
    print(f"\nrun id: {r.id}  (rate it: wb feedback {r.id} 1-5 \"what to change\")")
    if not r.matched:
        print("tip: no specialist matched. Create one: wb agents new \"describe the expert you need\"")
    if r.outputs:
        print("files: " + ", ".join(r.outputs) + "   (in data/workspace/; open them in the UI: wb ui)")
    if speak_cfg:
        _speak_run(speak_cfg, r)


def _ask(a: Assistant, task: str, args, speak: bool, lang: str | None = None, via_voice: bool = False) -> None:
    r = a.ask(task, images=args.image or [], agent=args.agent, model_key=args.model,
              allow_slow=True if args.slow else None, on_step=_show_step, lang=lang, via_voice=via_voice)
    _print_run(r, a.cfg if speak else None)


def mcp_cli(cfg, args) -> int:
    """`wb mcp ...`: manage connectors (MCP servers)."""
    import json as _json
    from . import mcp_client as mc
    act, rest = args.action, list(args.rest)
    if act == "list":
        specs = mc.servers(cfg)
        if not specs:
            print("No connectors. Presets: " + ", ".join(mc.PRESETS) + "   e.g.  wb mcp preset github GITHUB_PERSONAL_ACCESS_TOKEN=ghp_...")
        for name, tools in mc.catalogue(cfg).items():
            print(f"{name}: {len(tools)} tools  " + ", ".join(t["name"] for t in tools[:12]))
        return 0
    if act == "presets":
        for group, title in (("free", "FREE (no key)"), ("account", "YOUR ACCOUNTS (paste a key/token once)")):
            print(title)
            for name, p in mc.PRESETS.items():
                if p.get("group") == group:
                    extra = f"  key: {p['key']} ({p['get']})" if p.get("key") else ""
                    needs = f"  needs: {p['needs']}" if p.get("needs") else ""
                    print(f"  {name:<20} {p['why']}{extra}{needs}")
        print("Add one:  wb mcp preset NAME [KEY=value]")
        return 0
    if act == "preset":
        if not rest or rest[0] not in mc.PRESETS:
            print("presets: " + ", ".join(mc.PRESETS) + "   (details: wb mcp presets)")
            return 1
        name = rest[0]
        values = dict(kv.split("=", 1) for kv in rest[1:] if "=" in kv)
        spec, missing = mc.preset_spec(name, cfg, values)
        mc.add_server(cfg, name, spec)
        p = mc.PRESETS[name]
        print(f"added connector '{name}': {p['why']}")
        if missing:
            print(f"  still needed: {', '.join(missing)}" + (f"   get it: {p['get']}" if p.get("get") else "")
                  + (f"\n  then: wb mcp preset {name} {p['key']}=..." if p.get("key") else ""))
        else:
            print("  check it: wb mcp refresh")
        return 0
    if act == "add":
        if not rest:
            print("usage: wb mcp add NAME -- COMMAND ARGS   or   wb mcp add NAME --url https://... [--header Authorization='Bearer x']")
            return 1
        name = rest[0]
        if args.url:
            spec = {"url": args.url, "headers": dict(h.split("=", 1) for h in args.header if "=" in h)}
        else:
            if len(rest) < 2:
                print("give the command after --, e.g. wb mcp add github -- npx -y @modelcontextprotocol/server-github")
                return 1
            spec = {"command": rest[1], "args": rest[2:]}
        mc.add_server(cfg, name, spec)
        print(f"added connector '{name}'. Check it: wb mcp refresh")
        return 0
    if act == "remove":
        print("removed" if rest and mc.remove_server(cfg, rest[0]) else "no such user-added connector")
        return 0
    if act == "refresh":
        for name, tools in mc.catalogue(cfg, refresh=True).items():
            err = [t["description"] for t in tools if t["name"] == "_error"]
            print(f"{name}: " + (f"ERROR {err[0]}" if err else f"{len(tools)} tools: " + ", ".join(t["name"] for t in tools[:15])))
        mc.close_all()
        return 0
    if act == "call" and len(rest) >= 2:
        print(mc.connect(cfg, rest[0]).call_tool(rest[1], _json.loads(rest[2]) if len(rest) > 2 else {}))
        mc.close_all()
        return 0
    print("actions: list | preset NAME [KEY=VALUE] | add NAME -- COMMAND ARGS | add NAME --url URL | remove NAME | refresh | call SERVER TOOL '{json}'")
    return 1


def cloud_cli(cfg, args) -> int:
    """`wb cloud ...`: use Gemini / OpenAI / Groq / OpenRouter / Hugging Face / your own server instead of (or next to) Ollama."""
    from . import cloud
    act, rest = args.action, list(args.rest)
    if act == "set":
        if not rest or rest[0] not in cloud.PROVIDERS:
            print("providers: " + ", ".join(cloud.PROVIDERS))
            return 1
        cloud.save(cfg, provider=rest[0], enabled=True, **({"model": rest[1]} if len(rest) > 1 else {}))
        print(f"{rest[0]}: get a key at {cloud.PROVIDERS[rest[0]][3]}  then: wb cloud key <KEY>")
    elif act == "key" and rest:
        cloud.save(cfg, key=rest[0])
    elif act == "model" and rest:
        m = cloud.resolve_model(cfg, " ".join(rest))
        if not m:
            m = cloud.pick_best(cfg)
        cloud.save(cfg, model=m)
        print(f"model: {m}")
    elif act == "url" and rest:
        cloud.save(cfg, base_url=rest[0])
    elif act == "use" and rest and rest[0] in ("all", "big"):
        cloud.save(cfg, use_for=rest[0])
    elif act in ("on", "off"):
        cloud.save(cfg, enabled=act == "on")
    elif act == "models":
        ids = cloud.models(cfg, rest[0] if rest else "")
        cur = cloud.settings(cfg)["model"]
        for i, m in enumerate(ids, 1):
            print(f"{i:>3}. {m}{'   <- in use' if m == cur else ''}")
        print("Switch:  wb cloud model <number or part of the name>   (e.g. wb cloud model 2, wb cloud model flash lite, wb cloud model auto)"
              if ids else "no models listed (set a provider and key first)")
        return 0
    elif act == "best":
        m = cloud.pick_best(cfg)
        print(f"best working model for your key: {m}" if m else "no model answered (check the key / internet)")
        cloud.free_gpu(cfg)
        return 0 if m else 1
    elif act == "test":
        try:
            print(cloud.test(cfg))
        except Exception as e:
            print(f"FAILED: {e}")
            return 1
        return 0
    elif act != "status":
        print("usage: wb cloud status | set PROVIDER [MODEL] | key KEY | model NAME | url URL | use all|big | on | off | test | models")
        return 1
    s = cloud.settings(cfg)
    key = (s["key"][:4] + "..." + s["key"][-3:]) if len(s["key"]) > 10 else ("set" if s["key"] else "MISSING")
    state = "ON" if cloud.active(cfg) else "off (local Ollama only)"
    print(f"cloud: {state} | provider {s['provider'] or '-'} | model {s['model'] or '-'} | key {key} | used for {s['use_for']} | {s['base_url'] or ''}")
    from . import providers
    if p := providers.get(cfg):
        print("can: " + ", ".join(sorted(p.capabilities)))
    return 0


def ready(cfg) -> int:
    """`wb ready` (start.bat runs it): start Ollama, download missing models, install the headless browser, check ffmpeg.
    Safe to run every time: only missing things are fetched."""
    import shutil
    import subprocess
    from pathlib import Path as _P
    from .services import ensure_ollama
    from .llm import Ollama
    ok = True
    if not ensure_ollama(cfg):
        print("  !! Ollama is not installed or will not start. Install it: winget install -e --id Ollama.Ollama  (or https://ollama.com)")
        return 1
    print("  Ollama: running")
    try:
        have = Ollama(cfg).installed()
    except Exception as e:
        print(f"  !! cannot talk to Ollama: {e}")
        return 1
    from . import cloud as _cloud, providers as _prov
    brain = _cloud.active(cfg)
    if brain:
        print(f"  Brain: {_prov.summary(cfg)}")
    need = []
    tiers = ("fast",) if brain and brain["use_for"] == "all" else ("fast", "main", "vision", "chat")   # cloud does the work:
    for k in tiers:                                                                                   # only the small offline fallback
        n = getattr(cfg.models, k).name
        if n not in have and n not in need:
            need.append(n)
    for n in need:
        print(f"  downloading model {n} (one time; several GB)...")
        if subprocess.run(["ollama", "pull", n], check=False).returncode != 0:
            print(f"  !! could not download {n}; check the name in config.yaml")
            ok = False
    print("  Models: " + ("all present" if not need else "downloaded " + ", ".join(need)))
    pw = _P(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright"
    if not (pw.is_dir() and any(pw.glob("chromium*"))):
        print("  installing the invisible browser for web pages (one time)...")
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)
    print("  Web browser engine: ready")
    if not shutil.which("ffmpeg"):
        print("  !! ffmpeg not found (video editing). Install: winget install -e --id Gyan.FFmpeg   then reopen start.bat")
        ok = False
    else:
        print("  ffmpeg: found")
    extras(cfg)
    return 0 if ok else 2


def extras(cfg) -> None:
    """Optional parts: what each one unlocks, and the exact command when it is missing (nothing is downloaded here)."""
    from . import setup_tools, videogen, cloud
    from pathlib import Path as _P
    comfy = setup_tools.comfy_dir(cfg)
    have_comfy = (comfy / "main.py").exists()
    ckpts = list((comfy / "models" / "checkpoints").glob("*.safetensors")) if have_comfy else []
    kokoro = any(_P(cfg.resolve("data")).rglob("kokoro*.onnx")) if _P(cfg.resolve("data")).exists() else False
    p = cloud.active(cfg)
    rows = [
        ("Cloud brain", bool(p), f"{p['provider']}/{p['model']}" if p else "local only", "Connect tab or: wb cloud set gemini"),
        ("ComfyUI", have_comfy, "images/video engine", "wb setup --comfyui"),
        ("Real motion (Wan 2.2)", videogen.wan_ready(cfg), "story shots really move (18 GB)", "start.bat wan"),
        ("Image model (ComfyUI)", bool(ckpts), ckpts[0].name if ckpts else "story/thumbnail pictures offline",
         "ComfyUI Manager -> install an SDXL checkpoint"),
        ("Neural voice (Kokoro)", kokoro, "natural Urdu/Hindi/English voice", "start.bat extras"),
    ]
    print("  Optional parts:")
    for name, on, what, how in rows:
        print(f"    {'OK ' if on else '-- '} {name:<24} {what}{'' if on else '   -> ' + how}")


def main(argv: list[str] | None = None) -> int:
    from . import runtime
    runtime.hide_console_windows()
    p = argparse.ArgumentParser("wb", description="Local multimodal agent workbench")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--image", action="append", help="attach an image (repeatable)")
        sp.add_argument("--agent", help="force an agent")
        sp.add_argument("--model", choices=["fast", "main", "vision", "quality"], help="force a model tier")
        sp.add_argument("--slow", action="store_true", help="allow the big quality model")
        sp.add_argument("--speak", action="store_true", help="read the answer aloud")

    s = sub.add_parser("ask", help="run one task"); s.add_argument("task"); common(s)
    s = sub.add_parser("chat", help="interactive session"); common(s)
    s = sub.add_parser("voice", help="push-to-talk: press Enter, speak, hear the answer"); common(s)
    ag = sub.add_parser("agents", help="manage expert agents")
    ags = ag.add_subparsers(dest="sub", required=True)
    ags.add_parser("list"); ags.add_parser("pending")
    for n in ("show", "approve", "reject", "improve"):
        x = ags.add_parser(n); x.add_argument("name")
    x = ags.add_parser("new"); x.add_argument("request")
    s = sub.add_parser("feedback"); s.add_argument("run_id"); s.add_argument("rating", type=int)
    s.add_argument("note", nargs="?", default="")
    sub.add_parser("doctor")
    s = sub.add_parser("setup", help="install optional extras: GPU speech libs, Kokoro voice, ComfyUI (AI images/video), yt-dlp (video download)")
    for f in ("gpu", "kokoro", "comfyui", "video", "wan", "all"):
        s.add_argument("--" + f, action="store_true")
    sub.add_parser("comfyui", help="start ComfyUI in the background")
    s = sub.add_parser("selftest", help="test mic, speech, typing, background clicks, Ollama on THIS PC"); s.add_argument("only", nargs="?", default="")
    s = sub.add_parser("bg", help="run a task in the BACKGROUND and get your terminal back"); s.add_argument("task")
    s.add_argument("--agent"); s.add_argument("--model", choices=["fast", "main", "vision", "quality"])
    s.add_argument("--slow", action="store_true"); s.add_argument("--speak", action="store_true", help="say it aloud when done")
    sub.add_parser("jobs", help="list background jobs")
    s = sub.add_parser("job", help="show one job (status, steps, result)"); s.add_argument("job_id")
    s = sub.add_parser("stop", help="stop a background job"); s.add_argument("job_id")
    tl = sub.add_parser("tools", help="tools the assistant built for itself")
    tls = tl.add_subparsers(dest="tsub", required=True)
    tls.add_parser("list")
    for n in ("show", "off", "on", "rm"):
        x = tls.add_parser(n); x.add_argument("name")
    s = sub.add_parser("ui", help="open the web UI (chat, mic, jobs)"); s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    sub.add_parser("momentum", help="today's progress card from your run log")
    s = sub.add_parser("learn", help="research a topic and save a digest to the knowledge base"); s.add_argument("topic")
    s = sub.add_parser("kb", help="search the knowledge base"); s.add_argument("query")
    s = sub.add_parser("add", help="add files/folders (PDF, DOCX, TXT, ChatGPT .zip...) to the knowledge library"); s.add_argument("paths", nargs="+")
    sub.add_parser("library", help="list the knowledge library")
    s = sub.add_parser("globalize", help="move data/ (models, ComfyUI, memory) to one permanent folder and link it, so new versions reuse it"); s.add_argument("--dir", default="")
    sub.add_parser("kb-status", help="what the ChatGPT memory contains (per year / project)")
    s = sub.add_parser("import-chatgpt", help="load a ChatGPT export .zip into the knowledge base (stays on this PC). Safe to repeat: only new/changed chats are added"); s.add_argument("zip"); s.add_argument("--prune", action="store_true", help="also forget chats that are not in this export"); s.add_argument("--force", action="store_true", help="re-read even if this zip was imported before")
    sub.add_parser("overlay", help="floating always-on mic over any window (speak tasks, see replies)")
    sub.add_parser("app", help="EVERYTHING in one window: floating mic + web UI + Ollama started automatically (what Workbench.bat runs)")
    sub.add_parser("ready", help="check/fix what the app needs: start Ollama, download missing models, browser engine, ffmpeg (start.bat runs it)")
    s = sub.add_parser("mcp", help="connectors (MCP servers): list | preset NAME [KEY=VALUE...] | add NAME -- COMMAND ARGS | "
                                   "add NAME --url URL [--header K=V] | remove NAME | refresh | call SERVER TOOL '{json}'")
    s.add_argument("action", nargs="?", default="list")
    s.add_argument("rest", nargs="*")
    s.add_argument("--url", default="")
    s.add_argument("--header", action="append", default=[])
    s = sub.add_parser("video", help="hosted video engine for real action clips: status | set KEY [MODEL] | model NAME | audio on|off | off | presets")
    s.add_argument("action", nargs="?", default="status")
    s.add_argument("rest", nargs="*")
    s = sub.add_parser("cloud", help="cloud/self-hosted models: status | set gemini|openai|groq|openrouter|huggingface|custom [MODEL] | "
                                     "key KEY | model NAME | best | url URL | use all|big | on | off | test | models")
    s.add_argument("action", nargs="?", default="status")
    s.add_argument("rest", nargs="*")
    s = sub.add_parser("packs", help="skill packs (Claude SKILL.md format): list | import <folder or .zip> | remove NAME")
    s.add_argument("action", nargs="?", default="list")
    s.add_argument("rest", nargs="*")
    s = sub.add_parser("eval", help="self-evaluation: run the real test tasks in evals/tasks.yaml and score them (compare with last run)")
    s.add_argument("only", nargs="?", default="")
    s = sub.add_parser("autostart", help="start the floating mic automatically when you log in to Windows"); s.add_argument("state", choices=["on", "off"])
    s = sub.add_parser("clean", help="delete finished jobs older than N days"); s.add_argument("--days", type=int, default=30)
    s = sub.add_parser("say", help="speak text aloud (used by the floating mic)"); s.add_argument("text")
    s = sub.add_parser("browser", help="open the agent browser (its own Chrome window) so you can sign in to LinkedIn etc. once"); s.add_argument("url", nargs="?", default="https://www.linkedin.com/login")
    s = sub.add_parser("clone-profile", help="copy your Chrome sign-ins into the agent browser so it is already logged in everywhere")
    s.add_argument("--profile", help="Chrome profile folder, e.g. 'Profile 1' (default: the one you used last)"); s.add_argument("--list", action="store_true")
    s.add_argument("--close-chrome", action="store_true", help="close Chrome first (its login files are locked while it runs)")
    s = sub.add_parser("observe", help="learn how you reply to people from a screen (screenshots are deleted, only text kept)")
    s.add_argument("state", choices=["on", "off", "status", "forget"]); s.add_argument("--screen", type=int)
    s = sub.add_parser("pull", help="download the Ollama models named in config.yaml"); s.add_argument("--all", action="store_true", help="include the big 'quality' model")
    sub.add_parser("perf", help="where the time goes: model reloads, prompt vs generation speed, VRAM spill")
    sub.add_parser("autotune", help="measure 1-4 parallel tasks on YOUR GPU and keep the fastest setting (restarts Ollama a few times, ~5 min)")
    sub.add_parser("tune", help="speed tuning: parallel requests, flash attention, 8-bit KV cache (restarts Ollama)")
    args = p.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):   # Windows consoles default to cp1252 and crash on Urdu/emoji
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    cfg = load_config()
    if args.cmd != "globalize":
        from .globalize import auto
        auto(cfg.root, print)                      # one-time, automatic: data\\ becomes the shared folder every version uses
    a = Assistant(cfg)
    a.toolbox.ctx.confirm = _confirm
    try:
        if args.cmd == "ask":
            _ask(a, args.task, args, args.speak)
        elif args.cmd == "chat":
            print("wb chat  (type /quit to exit)")
            while (t := input("\nyou> ").strip()) != "/quit":
                if t:
                    _ask(a, t, args, args.speak)
        elif args.cmd == "voice":
            from .voice import lang_name, record, transcribe_full
            print("Voice mode: speak in any language. Press Enter, speak, then pause. Ctrl+C to stop.")
            while True:
                input("\n[Enter to talk] ")
                wav = record(cfg)
                if not wav:
                    print("(heard nothing)"); continue
                heard = transcribe_full(cfg, wav)
                print(f"you said ({lang_name(heard['language'])}): {heard['text']}")
                if heard["text"].strip():
                    _ask(a, heard["text"], args, speak=True, lang=heard["language"], via_voice=True)
        elif args.cmd == "agents":
            if args.sub == "list":
                for s_ in a.store.list_active():
                    print(f"{s_.name:22} [{s_.model_tier}] {s_.description}")
            elif args.sub == "pending":
                for s_ in a.store.list_proposed():
                    print(f"{s_.name:22} {'(replaces active) ' if s_.replaces else ''}{s_.description}")
            elif args.sub == "show":
                print((a.store.active / f"{args.name}.yaml").read_text(encoding="utf-8"))
            elif args.sub == "new":
                s_ = a.new_agent(args.request)
                print(f"Proposed '{s_.name}' with tools {s_.tools}.\nReview: agents/proposed/{s_.name}.yaml\nActivate: wb agents approve {s_.name}")
            elif args.sub == "improve":
                s_ = a.improve_agent(args.name)
                print(f"Proposed revision of '{s_.name}' ({s_.notes}).\nReview: agents/proposed/{s_.name}.yaml\nActivate: wb agents approve {s_.name}  (old version is backed up)")
            elif args.sub == "approve":
                print(f"activated '{a.store.approve(args.name).name}'")
            elif args.sub == "reject":
                a.store.reject(args.name); print("rejected")
        elif args.cmd == "feedback":
            a.feedback(args.run_id, args.rating, args.note); print("saved. Future runs of that agent will use it.")
        elif args.cmd == "momentum":
            print(a.momentum())
        elif args.cmd == "learn":
            r = a.ask(f"Learn about: {args.topic}. Search several credible sources, cross-check key facts, then save a "
                      "concise digest with kb_add (key facts, caveats, source URLs). Reply with the digest.",
                      agent="researcher", on_step=_show_step)
            _print_run(r)
        elif args.cmd == "add":
            from . import library
            from pathlib import Path as _P
            for raw in args.paths:
                p = _P(raw.strip('"'))
                for f in ([x for x in sorted(p.rglob("*")) if x.is_file() and x.suffix.lower() in library.SUPPORTED] if p.is_dir() else [p]):
                    try:
                        for r in library.add_file(cfg, f, background=False):
                            print(f"added {r['name']}: {r.get('status')} {r.get('error', '')}")
                    except Exception as e:
                        print(f"skipped {f.name}: {e}")
        elif args.cmd == "library":
            from . import library
            for r in library.list_items(cfg):
                print(f"- {r['name']} [{r['kind']}, {r['chunks']} parts, {r['status']}] {(r.get('summary') or '')[:120]}")
        elif args.cmd == "import-chatgpt":
            from .importers import import_chatgpt
            r = import_chatgpt(cfg, args.zip.strip('"'), prune=args.prune, force=args.force)
            print("this zip was already imported (use --force to redo)" if r.get("skipped") else
                  f"{r['new']} new, {r['updated']} updated, {r['unchanged']} unchanged chats; {r['total']} in memory ({r['chunks']} chunks written). Digests per year/project built.")
        elif args.cmd == "globalize":
            from .globalize import globalize
            from pathlib import Path as _P
            globalize(cfg.root, _P(args.dir.strip('"')) if args.dir else None)
        elif args.cmd == "kb-status":
            from .importers import overview
            print(overview(cfg))
        elif args.cmd == "autostart":
            import os
            from pathlib import Path as _P
            startup = _P(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup"
            vbs = startup / "WorkbenchMic.vbs"
            if args.state == "off":
                vbs.unlink(missing_ok=True)
                print("autostart off")
            elif os.name != "nt" or not startup.is_dir():
                print("autostart is Windows-only (Startup folder not found)")
            else:
                from . import runtime
                root = str(cfg.root.resolve())
                run_cmd = (f'"{sys.executable}" --overlay' if runtime.frozen()
                           else f'"{sys.executable.replace("python.exe", "pythonw.exe")}" -m workbench.cli overlay')
                vbs.write_text('Set s = CreateObject("Wscript.Shell")\r\n'
                               f's.CurrentDirectory = "{root}"\r\n'
                               f's.Run "{run_cmd.replace(chr(34), chr(34) * 2)}", 0, False\r\n', encoding="utf-8")
                print(f"autostart on: the floating mic will start at login ({vbs})")
        elif args.cmd == "pull":
            import subprocess
            names = []
            for k in ("main", "vision", "fast", "chat", "quality"):
                m = getattr(cfg.models, k)
                if (k != "quality" or args.all) and m.name not in names:
                    names.append(m.name)
            for n in names:
                print(f"ollama pull {n}")
                if subprocess.run(["ollama", "pull", n], check=False).returncode != 0:
                    print(f"  could not pull {n} (is Ollama running? check the model name in config.yaml)")
        elif args.cmd == "clone-profile":
            from . import chrome_profile as cp
            if args.list:
                for p in cp.list_profiles():
                    print(f"{p['dir']:12} {p['name']:20} {p['email']}{'   <- last used' if p['last_used'] else ''}")
            else:
                print(cp.clone(cfg, args.profile, close_chrome=args.close_chrome))
        elif args.cmd == "browser":
            from .tools import browser
            print(browser.open_for_login(cfg, args.url))
        elif args.cmd == "observe":
            from . import observer
            if args.state == "forget":
                observer.forget(cfg); print("deleted everything learned from your screen")
            elif args.state == "status":
                print(observer.load(cfg), f"- {len(observer.style_rows(cfg, 500))} replies learned")
            else:
                print(observer.save(cfg, on=(args.state == "on"), screen=args.screen))
                print("This only runs while the Workbench UI/app is open.")
        elif args.cmd == "perf":
            from . import perf
            print(perf.summarize(perf.rows(cfg)))
        elif args.cmd == "autotune":
            from . import perf
            perf.autotune(cfg)
        elif args.cmd == "tune":
            from .tune import apply
            apply(cfg)
        elif args.cmd == "say":
            from . import voice
            voice.speak(cfg, args.text)
        elif args.cmd == "clean":
            from . import jobs
            print(f"removed {jobs.prune(cfg, args.days)} old jobs")
        elif args.cmd == "overlay":
            from .services import ensure_ollama_background
            ensure_ollama_background(cfg)
            from .overlay import run as run_overlay
            run_overlay(cfg)
        elif args.cmd == "ready":
            return ready(cfg)
        elif args.cmd == "cloud":
            return cloud_cli(cfg, args)
        elif args.cmd == "video":
            from . import videogen as _vg
            act, rest = args.action, list(args.rest)
            if act == "set" and rest:
                _vg.save_engine(cfg, service="fal", key=rest[0], model=rest[1] if len(rest) > 1 else None, enabled=True)
            elif act == "model" and rest:
                _vg.save_engine(cfg, model=rest[0])
            elif act == "audio" and rest:
                _vg.save_engine(cfg, audio=rest[0].lower() in ("on", "true", "1", "yes"))
            elif act == "off":
                _vg.save_engine(cfg, enabled=False)
            elif act == "presets":
                for k, v in _vg.VIDEO_PRESETS.items():
                    print(f"  {k:<14} {v}")
                return 0
            e = _vg.engine(cfg)
            print(f"video engine: {('ON ' + e['model'] + (' + audio' if e['audio'] else '')) if e else 'off'}"
                  "   (key: https://fal.ai/dashboard/keys ; wb video set KEY [seedance-2.0|seedance-2.5|kling-3|<fal model id>])")
            return 0
        elif args.cmd == "mcp":
            return mcp_cli(cfg, args)
        elif args.cmd == "packs":
            from . import skillpacks
            if args.action == "import" and args.rest:
                added = skillpacks.import_from(cfg, args.rest[0])
                print(f"imported {len(added)} skill pack(s): {', '.join(added) or 'none found (needs folders with SKILL.md)'}")
            elif args.action == "remove" and args.rest:
                print("removed" if skillpacks.remove(cfg, args.rest[0]) else "no such user pack (built-in packs live in skills/)")
            else:
                for p in skillpacks.load(cfg):
                    print(f"{'built-in' if p['builtin'] else 'yours   '}  {p['name']:<28} {p['description'][:90]}")
            return 0
        elif args.cmd == "eval":
            from .services import ensure_ollama
            from . import evals
            ensure_ollama(cfg)
            r = evals.run(cfg, args.only)
            return 0 if r["passed"] == r["total"] else 1
        elif args.cmd == "app":
            from .services import ensure_ollama_background
            from .entry import _app
            ensure_ollama_background(cfg)
            return _app(cfg, cfg.root)
        elif args.cmd == "kb":
            from .knowledge import KB
            for h in KB(cfg).search(args.query, 5):
                print(f"- {h['title']}  ({h['source'] or 'no source'})\n  {h['snippet']}")
        elif args.cmd == "bg":
            from . import jobs
            jid = jobs.submit(cfg, args.task, agent=args.agent, model=args.model, slow=args.slow, speak=args.speak)
            print(f"started in the background: {jid}\nwatch: wb job {jid}   all: wb jobs   stop: wb stop {jid}")
        elif args.cmd == "jobs":
            from . import jobs
            for j in jobs.list_jobs(cfg):
                print(f"{j['id']}  {j['status']:8} {j['task'][:70]}")
        elif args.cmd == "job":
            from . import jobs
            j = jobs.read_job(cfg, args.job_id)
            print(f"{j['id']}  {j['status']}  agent={j.get('used_agent') or j.get('agent')}  {j.get('error','')}\ntask: {j['task']}")
            for s_ in jobs.steps(cfg, args.job_id):
                print(f"  · {s_['tool']}  {str(s_['result'])[:90]!r}")
            if (res := jobs.result(cfg, args.job_id)):
                print("\nRESULT:\n" + res)
        elif args.cmd == "stop":
            from . import jobs
            print(jobs.stop(cfg, args.job_id))
        elif args.cmd == "tools":
            from .tools import custom
            d = custom.tools_dir(cfg)
            if args.tsub == "list":
                for m in custom.list_meta(cfg):
                    print(f"{m['name']:24} {'on ' if m.get('enabled', True) else 'off'} {m['description'][:70]}")
            elif args.tsub == "show":
                print((d / f"{args.name}.py").read_text(encoding="utf-8"))
                print("# sources:", custom.list_meta(cfg) and next((m.get("sources") for m in custom.list_meta(cfg) if m["name"] == args.name), None))
            elif args.tsub in ("on", "off"):
                import json as _j
                mp = d / f"{args.name}.json"; m = _j.loads(mp.read_text(encoding="utf-8")); m["enabled"] = args.tsub == "on"
                mp.write_text(_j.dumps(m, indent=1, ensure_ascii=False), encoding="utf-8"); print(args.tsub)
            elif args.tsub == "rm":
                for ext in (".py", ".json"):
                    (d / f"{args.name}{ext}").unlink(missing_ok=True)
                print("removed")
        elif args.cmd == "ui":
            from .services import ensure_ollama_background
            ensure_ollama_background(cfg)
            from .ui import serve
            serve(cfg, port=args.port, open_browser=not args.no_browser)
        elif args.cmd == "setup":
            from . import setup_tools
            a_ = args.all
            r = setup_tools.run_setup(cfg, gpu=a_ or args.gpu, kokoro=a_ or args.kokoro, comfyui=a_ or args.comfyui, video=a_ or args.video,
                                      wan=args.wan)          # not part of --all: 18 GB, only when asked
            return 0 if all(r.values()) else 1
        elif args.cmd == "comfyui":
            from . import setup_tools
            print("ComfyUI running" if setup_tools.comfy_start(cfg) else "ComfyUI did not start")
        elif args.cmd == "selftest":
            from . import selftest
            return selftest.main(cfg, args.only)
        elif args.cmd == "doctor":
            return doctor(cfg, a)
    except KeyboardInterrupt:
        print("\nbye")
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _free_ram_gb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("tx", ctypes.c_ulonglong), ("ax", ctypes.c_ulonglong),
                            ("ex", ctypes.c_ulonglong)]
            m = MS(); m.l = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ap / 2**30
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable"):
                    return int(line.split()[1]) / 2**20
    except Exception:
        return None
    return None


def doctor(cfg, a: Assistant) -> int:
    ok = True
    for tool in ("ffmpeg", "ffprobe", "nvidia-smi"):
        found = shutil.which(tool)
        print(f"{tool:11}", found or "MISSING"); ok &= bool(found) or tool == "nvidia-smi"
    try:
        have = a.llm.installed()
        for k in ("fast", "main", "vision", "quality"):
            n = getattr(cfg.models, k).name
            print(f"model {k:8} {n:14}", "ok" if n in have else "not installed")
    except Exception as e:
        print("ollama: NOT REACHABLE", e); ok = False
    ram = _free_ram_gb()
    if ram is not None:
        print(f"free RAM    {ram:.1f} GB", "(low: close apps before video/large models)" if ram < 6 else "")
    if shutil.which("nvidia-smi"):
        import subprocess
        q = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, check=False).stdout.strip()
        if q:
            used, total = (int(x) for x in q.splitlines()[0].split(","))
            print(f"VRAM        {used} / {total} MiB used", "(other apps are using GPU memory; the 8B models need ~6 GB free)" if total - used < 6000 else "")
    import os as _os
    par = _os.environ.get("OLLAMA_NUM_PARALLEL", "")
    want = cfg.jobs.parallel
    print(f"parallel    jobs.parallel={want}; OLLAMA_NUM_PARALLEL={par or 'not set'}",
          "" if par == str(want) else f"(run tune.bat once so {want} tasks can really run at once)")
    from .tools import browser as _b
    exe = _b.find_browser()
    print(f"{'agent browser':11}", exe or "MISSING (install Google Chrome)")
    for mod, extra in (("playwright", "computer"), ("faster_whisper", "voice"), ("sounddevice", "voice"), ("pyttsx3", "voice"),
                       ("ddgs", "web"), ("trafilatura", "web"), ("mss", "computer"), ("pyautogui", "computer"),
                       ("PIL", "computer"), ("pyperclip", "computer"), ("pywinauto", "computer")):
        try:
            __import__(mod); print(f"{mod:15} ok")
        except ImportError:
            print(f"{mod:15} missing -> pip install -e \".[{extra}]\"")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
