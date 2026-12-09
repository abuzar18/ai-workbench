# Architecture and flows

## Process map
```mermaid
graph TD
  Mic[Microphone] --> OV[overlay.py floating mic]
  Browser[Web UI static/index.html] --> UI[ui.py HTTP server]
  OV --> D[dispatch.dispatch]
  UI --> D
  D -->|1 built-in skill| SK[skills.py: regex, no model]
  D -->|2 self-built skill| SB[skillbook.py: skills.json, fuzzy phrase match]
  D -->|3 new short PC command| SBB[skillbook.build_and_run: model writes a plan, run, save]
  D -->|4 quick chat / triage| R[(instant reply job)]
  D -->|5 task| J[jobs.submit]
  J -->|spawn| JR[jobrun process per task]
  JR --> A[Assistant.ask]
  A --> RT[router: agent + model tier]
  RT --> L[agents/loop.run_agent]
  L --> T[tools/*  registered with @register]
  T --> OL[Ollama, auto-started by services.py]
  T --> CU[ComfyUI API, auto-started]
  L --> OL
  JR --> FS[(data/jobs/id/*.json, steps.jsonl, result.md)]
  JR -->|failed short command| SBL[skillbook.learn_from_failure]
```
`start.bat` → `wb ready` → `wb app` → `entry._app`: UI server thread + overlay in the main thread (tkinter), one process. Chats are
separate sessions (`sessions.py`): every job carries its session; history (`jobs.recent_turns`) and the feed show only the open chat.

## Brain and providers (cloud.py, providers.py)
`Ollama.message` is the one entry for every model call: `cloud.route(cfg, model)` sends it to the connected provider (OpenAI-
compatible adapter: messages/tools/images converted both ways, Gemini thought_signature kept, busy/over-quota models step down)
or to local Ollama. `providers.py`: `Provider` (chat, tools, vision, frames) → `GeminiProvider` (+ video, stt, image, search,
motion), `OpenAIProvider` (+ stt via Whisper, image), `GroqProvider` (+ stt), OpenRouter / HuggingFace / Custom. Features ask
`providers.get(cfg).can(x)` and fall back locally: montage (`video_brain.analyse_best`: native video → frame sheets with any vision
model), speech (`voice.transcribe_full`), story images and motion (`videogen.animate`: provider → local Wan 2.2 in ComfyUI → camera
move on the still), live search (`tools/news.live_search`).
Every task is its own process so tasks are truly parallel and a crash in one cannot take down the rest.

## Team mode (orchestrator.py) and learning before the task (playbooks.py)
`Assistant.ask`: if `orchestrator.needs_team` (long or multi-part request, not the desktop operator) → `Team.run`:
PLANNER (JSON subtasks + needs) → PROMPT ENGINEER (instructions per subtask, small-model style) → `waves()` run in parallel
(ThreadPoolExecutor, own Ctx per specialist, existing agent or ad-hoc `AgentSpec` with the engineered prompt) → REVIEWER (score,
problems, redo) → one redo wave → SYNTHESIZER. All calls guarded; results recorded in playbooks + lessons.
Single-agent path: `playbooks.brief_for(task)` adds an [EXPERIENCE] block (similar past tasks: tools that worked, errors to avoid)
before the run; the run is recorded after (ok or failed).

## Web research (tools/web.py)
`search`: duckduckgo, brave, startpage, yahoo, mojeek in parallel → merged → simplified query if thin. `fetch_text`: cache →
httpx with browser headers (redirects re-checked against private addresses) → `_to_text` (trafilatura with tables + full page
text for listings) → `thin()` (JS shell / bot wall) → headless Chromium `_browser_get` → cache 12 h. `research`: model-written
phrasings → parallel search → ≤2 pages per site → parallel reads (45 s cap) → `passages()` → [n]-numbered evidence.

## Reliability layer for small models
- `llm.chat_json(llm, prompt, system, schema)`: Ollama structured outputs (JSON Schema in `format`) for planner, engineer, reviewer,
  skill designer, highlight checks; fallback to JSON mode; {} on failure.
- `agents/examples/<agent>.md`: few-shot correct runs added by `build_system` (outside the 4000-char YAML limit).
- `evals.py` + `evals/tasks.yaml`: `wb eval` = real tasks scored by checks (tools, files, words, time), history in data/evals/.
- Crawl/extract (`tools/crawl.py`): `crawl_site` BFS on one host (relevant links first), `extract_data` schema-forced rows → CSV.

## Connectors (MCP) and custom-app vision
- `mcp_client.servers(cfg)` (config.yaml `mcp.servers` + data/memory/mcp_servers.json) → `connect(name)` (pooled `Server`: stdio
  process or HTTP session) → `catalogue()` (cached tool list) → `menu()` ([CONNECTORS] block in agent hints) → tools
  `connectors_list` / `connector_call` (CONNECT, shown only when a server exists).
- `vision_ui.detect(img)`: RapidOCR text + OpenCV shapes → `match_text` (no model) or `marks` + `pick_with_vision` (schema) →
  `background._post_click`. Tools `win_find` (EYES) and `win_click_element` (ACT).

## Self-setup and start
`start.bat` → python/pip/winget checks → `wb ready` (`cli.ready`: ensure_ollama, pull missing models, playwright chromium, ffmpeg) →
`wb app`. By chat: MANAGE tools (`tools/self_manage.py`) shown when `SETUP_WORDS` match: connector_presets/add/remove (mcp_client),
skillpack_import (GitHub zip via codeload) / skillpack_create (writes data/memory/skillpacks/<name>/SKILL.md).

## Context budget (why tools are filtered)
num_ctx is 6144 tokens. `ToolBox.schemas(allowed, task, hints)` → `relevant()`: the agent's first 8 YAML tools (its core) + tools the
task names or that share 3+ description words with it + eyes for screen tasks + memory/ChatGPT/library only when mentioned + a
connector's `mcp_<server>__<tool>` tools only when the server is named; max 16; descriptions trimmed (`slim`). Calling a hidden
tool still works. Skill packs: `skillpacks.brief_for(task)` adds ≤1500 chars. test_team checks every agent stays < ~4.5k tokens.

## Order inside dispatch (fastest first)
1. `skills.run`: built-in regex skills (music, volume, Liked Songs, open app, Windows settings, time/date). ms, no model.
2. `skillbook.run_learned`: skills the assistant built (data/memory/skills.json), fuzzy phrase match (difflib ≥ 0.86). ms.
3. `skillbook.build_and_run`: only for short imperative text (`looks_like_command`). One small-model call returns a plan of fixed
   ACTIONS (media_key, open_app, open_uri, open_url, win_key, win_type, spotify_liked, wait); run now; saved only if every step worked.
4. chat mode / voice triage (instant answer from the resident model).
5. a background job (agent loop). A failed/stuck short command → `learn_from_failure` designs a skill for next time.
Plans are data: unknown actions, non-app URIs (file:, cmd) and Spotify search pages are rejected; 3 failures drop a skill.

## Voice task
mic blocks → `listener.Segmenter` → wav → `voice.transcribe_full` (faster-whisper; GPU if it validates, else CPU `small`; VAD +
hallucination filter) → `overlay._handle` (stop words, yes/no, wake word) → `dispatch` → result → `voice.speak` (Kokoro → pyttsx3 → SAPI).

## Task execution
`jobs.run_job`: run slot (`jobs.parallel` OS locks) → context incl. last exchanges → `Assistant.ask` → agent loop with nudges
(empty reply, asked a question, asked for a screenshot, one-line stub, repeat-abort, **fact check: files named in the answer must
exist**) → result.md + spoken summary. `active_count` scans every queued/running job of the last 2 days (not the newest N).

## Helper programs (services.py, setup_tools.py)
- Ollama: `llm.Ollama._req` → on ConnectError `services.ensure_ollama` starts `ollama app.exe` (tune.py env) under a lock, waits, retries.
  Also started in the background at app launch.
- ComfyUI: own venv in data/comfyui; `setup_tools.comfy_start` (hidden) when `generate_image` runs; models via ComfyUI-Manager.
- `wb setup`: `stream_run` pipes child output (the console-hiding patch makes un-piped output vanish), live status line, failure reason;
  PyTorch download resumable (`pip --resume-retries`, pip updated first).

## PC control (least intrusive first)
1. Instant skills / self-built skills (media keys, URIs, background launch).
2. `win_look / win_scan / win_click / win_type / win_key / win_scroll`: PrintWindow + PostMessage; no mouse/focus; no lock.
3. UI Automation (`ui_list/ui_click/ui_type/type_in_window`): falls back to focus+paste.
4. Real mouse/keyboard (`click/type_text/press_keys`): desktop lock (one task at a time). Looking (`look_at_screen`, `list_windows`) takes NO lock.
`open_app(name, background=true)`: SW_SHOWNOACTIVATE; `keep_user_focus` minimises a window that steals focus (title must match the app).
Websites: agent browser (own Chrome profile, CDP), numbered elements, `browser_read_all` for whole pages.

## Models and memory budget (8 GB VRAM)
qwen3.5:4b resident for everything (`router.prefer_small`), `num_ctx` 6144, `OLLAMA_NUM_PARALLEL` = `jobs.parallel`. GPU work besides the LLM: Whisper (CUDA when it validates), NVENC video encoding (`video.encoder: auto`), parallel vision checks, parallel team specialists. Libraries: `deps.ensure` installs the BEST one on first use.
Exceptions that use `models.main` (qwen3:8b): agents in `router.big_agents` (shorts_editor: the 4B faked edits) and the dubbing
writer (`video_ai.writer_model`; the 4B dropped sentences). A swap costs ~10-30 s once.

## Media and AI video (tools/media.py, tools/video_ai.py, tools/comfy.py)
- Folders: uploads/ (📎, same name + size reused), downloads/ (links), edits/ (temp), exports/ (finished), gallery/me/ (the user's face, profile.json), images/. `import_file` searches the workspace first; `_in` finds a name in any of these folders. Web UI Files tab lists them (View / Download ?dl=1 / Show in Explorer).
- `find_highlights` (tools/highlights.py): motion + loudness + spikes per 0.5 s → best windows → vision model rates 3 frames each (75 % weight).
- `make_short`: ONE call: cut (`last_seconds` = the END; `auto=true` = find_highlights) → 9:16 → transcribe → captions + animated title; style 'punchy' = push-in, zoom punch + flash on the peak, fades, progress bar. Output exports/, temp edits/.
- `dub_video`: transcribe → `translate_lines` (big model, JSON per 25 lines, user `guide`) → Kokoro per line (≤1.6x to fit) → `build_track` → mix + .srt.
  Urdu: no Kokoro voice → Devanagari text spoken by the Hindi voice (`_to_devanagari` fixes Roman/Urdu-script output).
- `narrate_script`: the user's script word for word, `[mm:ss]` lines placed at that time, ≤1.35x to fit.
- `overlay_picture`: default = the user's gallery face; ringed circle; animate 'talk' (bobs during `speech_spans`) / 'pop'. `generate_image`: ComfyUI txt2img graph via /prompt, /history, /view.

## Observer (learn the user's style)
`observer.py`: periodic screenshot → vision model → (partner, their message, the user's reply) → `replies.jsonl` → `humanize.style_guide`.

Generated module graph: `docs/DEPENDENCY_GRAPH.md`; symbol index: `docs/CODE_MAP.md` (`python scripts/make_graph.py`).
