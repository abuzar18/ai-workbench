# ai-workbench: project report (state, problems, decisions)

Owner: Abuzar (Lahore). PC: RTX 3070 8 GB, 32 GB RAM, Windows 11, Ollama 0.40, Python 3.11. Version: **0.36.0** (2026-11-20).
Read this + CLAUDE.md to continue work without re-reading the code. Per-change details: CHANGELOG.md.

## 1. Goal
Fully local assistant: voice (any language) + text; one app that manages everything (models, browser, ComfyUI, apps); picks the
agent/model itself; builds its own tools AND skills; controls PC/browser/camera in the background without touching the user's
mouse/keyboard; many tasks at once; edits/dubs videos; writes in the user's style; sellable (installer, EXE).

## 2. What exists
| Area | Feature | Where |
|---|---|---|
| Launch | `Workbench.bat` → `wb app`: mic + web UI in one process; Ollama auto-started | entry.py, cli.py, services.py |
| Voice | floating mic, any language, stop/yes/no by voice, wake word | overlay.py, listener.py, voice.py |
| Instant skills | music/volume/Liked Songs/open app/settings/time, no model | skills.py |
| Self-built skills | model writes a plan from fixed actions, runs, saves; learn from failures; save/list/forget tools | skillbook.py, tools/skilltools.py |
| Agents | 11 YAML agents; router keyword → model; `big_agents` keep 8B | agents/active, router.py |
| Parallel | process per task, `jobs.parallel` slots (8), desktop lock only for real input | jobs.py, locks.py |
| PC control | background launch + focus hand-back, win_* PostMessage, UIA, real-input fallback, media keys | tools/screen.py, background.py |
| Browser | agent browser (own Chrome profile, CDP), whole-page read | tools/browser.py |
| Video | find_highlights (motion+sound+vision), make_short (auto, punchy animations), dub_video, narrate_script, overlay_picture (talking face), video_download | tools/highlights.py, video_ai.py, media.py |
| Team mode | planner → prompt engineer → parallel specialists (incl. ad-hoc agents) → reviewer (+1 redo) → synthesizer | orchestrator.py |
| Learn before | playbooks: similar past tasks (what worked / failed) injected before the run; reviewer problems → lessons | playbooks.py |
| Libraries | best library per job, auto-installed (`deps.ensure`, `use_library`) | deps.py |
| Web | 5 search engines in parallel, browser-header fetch + headless Chromium fallback (JS pages, bot walls), table/listing-aware text, 12 h cache, `research` = one-call multi-query, multi-page evidence with [n] sources | tools/web.py |
| Crawl / extract | `crawl_site` (same-site, relevant links first) and `extract_data` (schema-forced rows → CSV): local Firecrawl/Crawl4AI | tools/crawl.py |
| Reliability for small models | schema-constrained JSON for every planning/review call, few-shot examples per agent, `wb eval` self-evaluation (6/6 on the PC) | llm.chat_json, agents/examples, evals.py |
| Connectors | MCP servers (GitHub, Notion, Playwright, filesystem, any npm/uvx/HTTP server) as agent tools | mcp_client.py, tools/connectors.py |
| Self-setup by chat | add/remove connectors, import skill packs from GitHub, create new packs itself | tools/self_manage.py |
| One launcher | start.bat: installs what is missing (Python libs, Ollama, ffmpeg, models, browser) then starts | start.bat, cli.ready |
| Skill packs | 15 built-in expert methods (Claude SKILL.md format), auto-picked per task; import Claude skills from GitHub | skillpacks.py, skills/ |
| Context budget | only relevant tools per task (core 8 + matches, max 16): 2.3-4.2k tokens instead of 6-7.5k | tools/base.py relevant() |
| Custom-app clicking | OCR + shape detection + vision pick, background click | tools/vision_ui.py |
| Gallery / files | gallery/me (user's face), uploads/edits/exports folders, Files tab with download + open folder | tools/gallery.py, ui.py, static/index.html |
| Images | generate_image via ComfyUI API (auto-start) | tools/comfy.py |
| Knowledge | library + ChatGPT export import, kb_search | library.py, importers.py |
| Setup | `wb setup --gpu --kokoro --video --comfyui` with status line + reasons + resumable PyTorch | setup_tools.py |

## 3. Measured on the user's PC
- LLM: qwen3.5:4b 103 tok/s alone, 33 tok/s each at 8 parallel (autotune chose 8).
- Skill design call (4B): 1.5-4 s. Instant skills: ms.
- Dub 10.6 s clip → Urdu: 29 s with the 8B writer (10 s with 4B but it dropped sentences). Overlay 0.7 s. narrate_script 12 s clip: 7 s.
- yt-dlp 19 s YouTube clip: 3.7 s. ComfyUI install: PyTorch 16 min + requirements 8 min on this connection.
- Valorant request "last 10 to 15 sec, edit beautifully" on a 300 s 1.8 GB clip: 68 s with make_short + 8B → seconds 285-300, 9:16, captions, title.
- find_highlights on that clip: 39 s (signals 28 s + vision). Full agent request 'beautiful edit, best 15 s khud dhoondo, meri photo': 146 s, one make_short call. make_short(auto) + punchy + title: 49 s; face bubble with talk animation: 3 s.

## 4. Problems found and fixed (newest first; older ones in CHANGELOG)
| Symptom the user saw | Root cause | Fix (version) |
|---|---|---|
| Team: desktop agent used to 'save a file' (camera!), one Ollama repeat error killed the job | planner freedom, no guards | planner rule, desktop agent excluded, guarded calls, repeat retry (0.27) |
| 8B agent: whole video as a 'short', folder as picture, wrong times, promised instead of doing, said photo added when not, invented alternatives | small-model tool misuse + hallucinated reports | tools default/resolve safely, face=true, loop nudges, truthful 'Done by the tools' footer (0.26) |
| Editor grabbed any 15-30 s, edits looked plain | no analysis of the footage, no effects | find_highlights + vision rerank, auto, punchy animations, title, talking face (0.26) |
| Could not find/download edited videos | everything in out/ with no UI | uploads/edits/exports folders, Files tab, download + open folder (0.26) |
| Tasks failed "Ollama is not running" / WinError 10061 | Ollama app was closed; nothing started it | services.ensure_ollama + retry in every model call, start at launch (0.25) |
| "edit beautifully last 10-15 sec" cut 15-30 s, then claimed files it never made | 4B model misread "last", chained 4 tools, hallucinated results | make_short one call with last_seconds, 8B for shorts_editor, fact check of named files (0.25) |
| Same 1.8 GB clip stored 3 times | each attach re-uploaded | upload reuses same name + size (0.25) |
| import_file could not find clips/... | searched only Downloads etc. | workspace first (0.25) |
| "next gaana lagao", "playlist like music lagao" did nothing | patterns too narrow; no Liked Songs skill | wider patterns, verified Liked Songs, self-built skills (0.24) |
| `setup` said only "FAILED comfyui" | hidden child consoles swallowed pip/git output; 2.5 GB download restarted from zero on a drop | stream_run status line + reasons, resumable pip (0.23) |
| Parallel tasks queued when they only looked at the screen | look tools took the desktop lock for the whole task | LOOK_TOOLS take no lock (0.22.2) |
| busy/active count wrong after ~12 chats | only newest 12 jobs scanned | scan live jobs of 2 days (0.22.2) |
| Regex `\b` written as a backspace byte (shortcut picker, fact check) | escape lost while editing through a shell heredoc | fixed; sources scanned for control chars (0.25) |

## 5. Tests
~380 tests, `python -m pytest -q` (~2.5 min on the PC; pytest.ini_options sets testpaths/pythonpath). Real-PC runs done in this
session: Kokoro Hindi voice, real dub + overlay + narrate, yt-dlp download, ComfyUI install, skill design with the real model,
the Valorant edit job. Tests never start the real Ollama or build skills with it (conftest guards) and close their own Chrome.

## 6. Known problems / not verified yet (what is lagging)
- **Not tried on the PC yet**: real-motion story shots (Gemini Omni needs the paid tier: free = 0/day, measured; local Wan 2.2
  needs `wb setup --wan`, 18 GB), Gemini/Groq/OpenAI speech-to-text with the user's real voice, OpenAI images, frame-sheet video
  analysis with a non-Gemini model, executing a self-built skill end to end, generate_image (no SDXL checkpoint yet), `wb app`.
- **Verified on the PC (0.33-0.36)**: Liked Songs warm 8 s / cold 22 s with focus kept; montage with Gemini (13 kills found, 78 s,
  screen-text check); reacting avatar from the user's photo; story part with 4 Flux character sheets + neural Urdu voice;
  live_search dated news; Chrome without the profile picker; chats isolated in a real browser; Gemini chat + tool calls.
- **Gemini free tier limits** (measured 2026-11-20): Omni video 0/day, image models 429, the strong 4.x models over quota or busy,
  search grounding 429 after a day of testing. The code backs off and says so; the paid tier unlocks the best results.
- 4B model quality: bad skill phrases, wrong settings page without the built-in table, fakes multi-step work → big model for
  video, fact check, one-call tools. Screen reading / long reviews are still weaker on 4B.
- 8 GB VRAM: ComfyUI SDXL + Ollama together may spill to RAM (slow). No automatic unloading of Ollama before image generation.
- Urdu voice = Hindi Kokoro voice reading Devanagari; some words come out slightly off (model spelling).
- The talking/reacting avatar is a cut-out with pop/bounce/shake animation, not lip-sync. Lip-sync (LivePortrait / MuseTalk) is planned (repo_catalog).
- Highlight picking depends on the 4B vision model's judgement; it can differ between runs (it reports alternatives).
- Web research (fixed in 0.28: mice task 2/10 → 8/10 with a real guide). Remaining: Cloudflare-walled shops (czone) stay unreadable; some sites time out from Pakistan; the small model still adds labelled guesses ('assumed') to fill gaps; `research` takes ~40-80 s uncached when several pages need the browser.
- Team mode costs time (320 s for a 3-part research task): worth it for big tasks only; short tasks stay single-agent.
- Playing a SPECIFIC song/artist/playlist by name needs the agent to click (no Spotify Web API).
- ComfyUI video: Wan 2.2 TI2V 5B is wired (videogen.wan_clip) but not run on the PC yet (models not downloaded).
- Cloud brain: built (Gemini/OpenAI/Groq/OpenRouter/HF/custom, providers.py); every feature asks the provider what it can do.

## 6b. What the best assistants do and where we stand (researched 2026-11-20)
| Pattern (who) | Here |
|---|---|
| Hybrid UI Automation + vision + real input, non-disruptive (Microsoft UFO2) | yes: win_* / UIA / real-input fallback, background launch |
| Browser agent with numbered elements / accessibility snapshot (browser-use) | yes: agent browser (CDP) |
| LLM-ready crawling & schema extraction (Firecrawl, Crawl4AI) | yes: research, crawl_site, extract_data (local) |
| Role-based multi-agent teams, plan-and-execute (CrewAI, LangGraph, DeepAgents) | yes: team mode + prompt engineer + reviewer |
| Structured outputs for reliability (Ollama JSON Schema) | yes: chat_json everywhere plans/reviews are parsed |
| Few-shot tool examples (LangChain study: small models + examples ≈ big models) | yes: agents/examples |
| Evals after every change (Agenta, Langfuse, Pydantic AI) | yes: wb eval |
| MCP connectors to external tools (Goose, Jan, AnythingLLM) | yes (0.30): stdio + HTTP client, `wb mcp`, connector tools for every agent |
| Long-term memory of the user (Letta/mem0, Khoj) | partial: lessons, playbooks, library, ChatGPT import |
| Code-writing agent with sandbox (smolagents, OpenHands) | partial: custom tools run in a subprocess |
| Vision parsing of custom controls (OmniParser in UFO2) | yes, light (0.30): OCR + shapes + set-of-marks, `win_click_element` |

## 7. Decisions and reasons
- Speed order in dispatch: built-in skill → self-built skill → build a skill → chat → agent job.
- Skills are data plans over a fixed action list, never generated code: fast, safe to replay, easy to drop.
- Small model resident by default; 8B only where quality decides the result (video editor, dub writer).
- One-call tools (make_short) beat tool chains for small models.
- PostMessage/PrintWindow/background launch over SendInput: the user keeps their mouse and focus.
- Process per task, OS file locks, atomic JSON writes.
- Docs generated from code (CODE_MAP) so agents read ~7 % of the tokens.

## 8. Checklist on the PC
1. `Workbench.bat`. 2. Say "gaana lagao", "next gaana lagao", "liked songs lagao" while typing in another window.
3. Say a new command ("bluetooth settings kholo") twice: 2nd time must be instant (check data/memory/skills.json).
4. 📎 a clip + "last 15 sec ka beautiful short banao". 5. ComfyUI: install an SDXL checkpoint, then "ek valorant thumbnail banao".
6. `selftest.bat`.

## 9. Next steps (priority)
1. Verify the section 6 items on the PC (Spotify background, Liked Songs, self-built skill end to end, generate_image, `wb app`).
2. Add your account connectors (`wb mcp presets` lists them with where to get each key) and an eval task per connector; OAuth-only hosted servers (Canva, Figma) need an OAuth flow (not built).
3. More `wb eval` tasks (team research, dub, PC control) and run it after every change.
4. Try `win_click_element` on Spotify/Discord/games and add eval tasks for it; icon-only detection quality depends on the 4B vision model.
5. Live per-specialist progress cards in the UI; skill management (list/forget) in the UI.
6. Lip-synced talking avatar from the gallery photo (LivePortrait / MuseTalk ComfyUI nodes); run Wan 2.2 on the PC and tune speed.
6b. Real motion: decide paid Gemini tier (Omni) vs local Wan 2.2 (18 GB); then verify a full story part with moving shots.
7. Unload/limit Ollama while ComfyUI renders (8 GB VRAM).
8. Installer + fresh-PC test.
