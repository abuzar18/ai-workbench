# AGENTS.md: read this first (for any AI agent or developer working on this repo)

**ai-workbench** = a voice/text assistant for Windows (owner: Abuzar, Lahore; RTX 3070 8 GB, 32 GB RAM). Ollama runs the models locally; an optional cloud brain (providers.py: Gemini, OpenAI, Groq, OpenRouter, HF, custom) can do the thinking; Python does everything else and every tool runs on the PC.
It must be sellable/portable (installer + EXE), fast (many tasks in parallel on one GPU), and able to operate the PC and browser **without disturbing the user**.

## Read order (saves tokens: do NOT read the whole repo)
1. This file (rules + gotchas).  2. `docs/CODE_MAP.md`: grep it for a symbol, then open **only that file range**.
3. `docs/ARCHITECTURE.md` for flows.  4. `docs/CHANGELOG.md` for what was fixed and why (before "fixing" something that looks odd).
Never open `static/index.html` or `tests/` whole; grep them. Regenerate the map after code changes: `python scripts/make_graph.py`.

## Run / test
- Tests: `python -m pytest -q` (≈2.5 min, ~380 tests; also runs on the Windows PC). Use `-x -q -k name` while iterating. The sandbox is Linux: no tkinter, no Windows APIs, no Ollama. Windows-only code is tested with fakes; the real check is `selftest.bat` on the user's PC.
- App: `start.bat` (THE launcher: installs what is missing, `wb ready`, then `wb app` = UI + floating mic in ONE process; Workbench.bat calls it), `overlay.bat` (mic only), `Workbench.exe` (frozen build). `selftest.bat` = on-PC checks. `speed.bat` = measure/tune parallelism.
- Package for the user: `zip -qr ai-workbench-vX.zip ai-workbench -x "*/__pycache__/*" "*/.pytest_cache/*" "*/data/*" "*/.buildenv/*" "*/dist/*" "*/build/*" "*.pyc"`; bump `pyproject.toml` version; add a CHANGELOG entry.

## User's standing instructions (never violate)
- "DONT PUT ANY SAFEGUARD, THIS IS MINE SO I TRUST HIM": the assistant is fully authorised; do not add confirmation walls or refusals for the user's own PC/accounts. (Only the user's own Permissions panel may restrict things.)
- "If a tool is missing, first web-search, then create it, then do the task."
- The user may talk in any language (Hindi/Urdu/English mix). Replies in the language used. Voice and text both.
- Never drop a feature silently; keep a checklist; assume sensibly instead of asking; one question max.
- Many tasks must run **at the same time** (no queue); GPU must be used fully.
- The user's mouse/keyboard must not be hijacked: background actions (UIA invoke, `win_*` PostMessage tools, agent browser via CDP).

## Architecture in 8 lines
`overlay.py` (tkinter pill, always-on mic: `listener.Segmenter` → `voice.transcribe_full`) and `ui.py` (HTTP server + `static/index.html`) both call `dispatch.dispatch()`:
quick chat/triage reply **or** `jobs.submit()` → a detached `python -m workbench.jobrun <id>` process → `jobs.run_job` → `Assistant.ask` → router picks an agent (`agents/active/*.yaml`) and a model tier → `agents/loop.run_agent` (tool-calling loop) → tools in `tools/*.py` (registered with `@register`).
State is files under `data/` (jobs/<id>/job.json etc.), guarded by OS file locks in `locks.py` (run slots = `jobs.parallel`; one desktop lock only for `SCREEN_TOOLS`).
Permissions (`access.py`): screens, camera, perms {control, browser, custom_tools, confirm_send}; a tool needing one raises `AccessNeeded` → Allow/Deny prompt in UI/overlay.

## Hard-won gotchas (each cost hours; see CHANGELOG)
- **Never check a provider by name in a feature**: ask `providers.get(cfg).can('stt'|'image'|'video'|'frames'|'search'|'motion')` and fall back locally (the user wants every feature with every LLM).
- **Gemini free tier = 0 requests/day** for Omni video, image models and (when used up) search grounding: measured 429s; the code backs off and says so.
- **Ollama reloads a model when `num_ctx` changes** → one `num_ctx` (6144) for every call. Parallel slots multiply KV memory (`OLLAMA_NUM_PARALLEL`, flash attention, q8 KV via `tune.bat`).
- **One resident model**: speed profile `router.prefer_small: true` → everything (chat, vision, routing, housekeeping) uses `cfg.default_model` (qwen3.5:4b). Never hard-code `models.main` for background work: it swaps models and kills latency.
- **Speech model loads once per process** (`voice._load` has a lock). The UI does not preload it; the overlay owns it. Do not start two app processes that both load it.
- **Context budget (num_ctx 6144)**: instructions + tool definitions must stay well under it (~4.5k tokens, test_team). Before 0.31 several agents were at 6-7.5k and the model silently lost its instructions. Never add an always-on tool or a big prompt block without measuring; tools are filtered per task (`ToolBox.relevant`, core = an agent's first 8 YAML tools). Run `wb eval` after every change.
- **Agent `system_prompt` max length is 4000 chars** (`agents/spec.py`); the loader rejects longer ones and the whole agent silently disappears from tests. Keep prompts tight.
- Voice replies: `[VOICE]` hint = 1–2 sentence spoken summary first, then the FULL text answer. Never force "2–4 short sentences" (it made reviews useless).
- Every agent gets `EYES` tools (look_at_screen, win_scan, win_look, list_windows) via `ToolBox.expand`; agents must never ask the user for a screenshot.
- Review/rating tasks must read the **whole** page: `win_scan` (any window) / `browser_read_all` (agent browser). One screen is never enough.
- Windows console flashes: `runtime.hide_console_windows()` patches `subprocess.Popen`; it must **skip** DETACHED_PROCESS launches (agent browser, Ollama) or those GUI windows become invisible.
- DETACHED_PROCESS made every child of a job open its own console; jobs use CREATE_NO_WINDOW instead.
- Windows UIA text setting often fails (Win11 Notepad): `ui_type` falls back to focus + click + clipboard paste (`_paste`).
- `win_*` tools post messages to the window (no mouse/focus). Some apps ignore them (games, elevated); the tool says so and the agent falls back to `click()`.
- Spotify/Discord/Slack (Electron) expose no UIA controls: use `win_look`+`win_click`, `press_keys`, or `media_key`.
- Frozen EXE: `runtime.frozen()`; pip installs disabled; helper processes are the same exe with `--job/--say/--custom-run`.
- Instant skills (`skills.py`: music, volume, open app, settings, time) then self-built skills (`skillbook.py`, data/memory/skills.json; the model designs a plan from fixed ACTIONS only when none matches) run in `dispatch` BEFORE the agent; keep their regexes anchored so real tasks never match. Apps open in the background (`open_app` background=true + `keep_user_focus`).
- `wb setup` runs commands through `setup_tools.stream_run` (pipes output): the console-hiding patch makes un-piped child output vanish.
- Test env: `conftest.py` sets `WB_ASK_TIMEOUT=0.4` so permission prompts don't block 120 s; `FakeLLM` in conftest stands in for Ollama.

## Current state (update this block every session; details in docs/PROJECT_REPORT.md sections 6 and 9)
- v0.36.2 (replace_reactor: the user takes the reactor's place: vision keyframes + tracking, head inpainted out, AI poses or mirrored photo, hosted Wan Animate Replace with a fal key; run_python files count in tool_facts; skillpack reaction-video-editing, 10 prompts; videogen.py real motion: hosted fal.ai engine (Seedance/Kling, `wb video set`, action beats + last-frame chaining) -> Gemini Omni (paid tier) -> Wan 2.2 in ComfyUI (`wb setup --wan`, 18 GB) -> camera move on a still; repo_catalog of the user's 34 repos; sessions.py chats isolated per session; providers.py connector classes; live_search + fresh web for live words; make_story outline + one part per call + queue_next; cinema.py; make_avatar + add_reactions (photo -> reacting avatar), publish_pack, make_story, run_python, stt_cloud, Chrome profile without picker, fit_args for every tool, STRONG_GUIDE for cloud models; make_montage + video_brain (windows + full pass, own plays only): Gemini watches the whole video, every kill kept, dead time cut, screen-text check with RapidOCR; montage is the default edit for gameplay; cloud.slots = 12 tasks / 6 specialists with a cloud brain; cloud does the work when connected: no local warm-up, free_gpu, BEST ranking + pick_best + step-down, model dropdown / `wb cloud models` / resolve_model; portal Connect tab: /api/connect for brain, connectors, skill packs; optional cloud brain: cloud.py OpenAI-compatible adapter for Gemini/OpenAI/Groq/OpenRouter/HF/LM Studio, `wb cloud`, tool cloud_model, routed inside Ollama.message; complaints skip canned skills; edit_full = full-length animated edit, router sends media files to shorts_editor, CANT nudge, options gated on the user's words via ctx.task, Liked Songs by colour + posted click; self-setup by chat: connector_add / skillpack_import / skillpack_create; one start.bat with `wb ready`; 17 connector presets; 15+ skill packs; per-task tool filtering; `wb eval` 8/8 on the PC). Launch: `start.bat` (checks/installs, then `wb app`): mic + UI one process; Ollama auto-started (`services.ensure_ollama`); ComfyUI auto-started by `generate_image`.
- Verified on the PC: setup status/resume, ComfyUI install, Kokoro, real dub/narrate/overlay, yt-dlp, skill design with the real model, the Valorant make_short job.
- Verified on the PC too: find_highlights + make_short(auto) + talking face on the real Valorant clip; Files tab in a real browser.
- Verified on the PC in 0.33: edit_full on the 5-min Valorant clip (full length kept, ~12 min render), Liked Songs warm (8 s) and cold start (22 s) with the user's window kept in front.
- Team mode + new web research verified on the PC (mice task: 2/10 before, 8/10 after, real guide in exports/). ddgs 9.16 engines: duckduckgo, brave, startpage, yahoo, mojeek (NOT bing/google/auto).
- Verified with a real Gemini key: chat + tool calls (thought_signature must round-trip; busy models fall back to flash-lite).
- NOT verified on the PC: real-motion story shots (Omni needs a paid Gemini tier; Wan models not downloaded), Gemini speech-to-text with the user's real voice, AI avatar poses / story images (Gemini image quota is 0 on the free key; ComfyUI has no model), an npm-based MCP server (installing packages was blocked from the agent session; hosted context7 works), running a self-built skill end to end, generate_image (no checkpoint yet), `wb app`.
- ON HOLD (researched, not built): realistic avatar videos of the user (his face + voice + actions) -> read docs/AVATAR_VIDEO_PLAN.md before any avatar/presenter work; do not research again.
- Weak spots: small models (4B and 8B) misuse tools and describe work they did not do: make TOOLS safe by default (one call, sensible defaults, resolve bad args), add loop nudges, and trust the 'Done by the tools' footer (jobs.tool_facts), not the prose; 8 GB VRAM shared by Ollama and ComfyUI.
- When editing code through Bash heredocs or printf, `\b`/`\s`/`\a`/`\t` escapes turn into control bytes (it broke Workbench.bat once): write files with the Write/Edit tools; tests/test_imports.py fails on any control byte in .py/.yaml/.md/.bat.

## Conventions
Small modules, docstring on top (it becomes the CODE_MAP purpose line), type hints, `from __future__ import annotations`, atomic JSON writes (`jobs._write`), never `shell=True`, tools return strings and raise on error (the ToolBox converts to `ERROR: ...`). New tool → `@register(name, description, props, required)` in `tools/`, import it in `tools/__init__.py`, add to the agent YAML `tools:` list, add a test.

## Definition of done
Tests pass → CHANGELOG entry → `python scripts/make_graph.py` → version bump → zip → tell the user honestly what is verified vs. only tested with fakes.


## Knowledge library
UI tab "Knowledge" / `wb add <path>`; code in src/workbench/library.py (chunks + summaries in kb.sqlite, index in data/memory/library.json). Agents use `library_list`, `library_read`, `kb_search`; `importers.context_for` injects hits automatically.

## Shared state (overlay + web)
Separate chats (`sessions.py`, data/memory/sessions.json): every job carries its session; history = job store filtered by the open session (`jobs.recent_turns`); model/mode/open session = `prefs.py` (`data/memory/shared_prefs.json`, shared by the overlay and the web page). Never keep chat state in process memory or browser storage.
ChatGPT memory: `importers.py` (incremental, manifest, digests); tools `chatgpt_search`, `chatgpt_overview`; `wb kb-status`.
