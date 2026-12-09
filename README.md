# ai-workbench v0.36

A voice + text assistant for Windows. You talk to ONE app; it starts and drives everything else itself (Ollama models, the agent
browser, ComfyUI, ffmpeg, Spotify, Windows settings). Local by default (nothing leaves the PC); optionally a cloud brain (Gemini,
OpenAI, Groq, OpenRouter, Hugging Face or your own server) does the thinking while every tool still runs on this PC.
History of every change and why: `docs/CHANGELOG.md`. Developers / AI agents: `CLAUDE.md` (= `AGENTS.md`) first.

Case study (architecture, decisions, what broke and how it was fixed): https://abuzar18.github.io/projects/ai-workbench/

## What's inside (engineering summary)
- **Routing, cheapest path first:** built-in skills with no model call, then learned skills, then a skill built once by the model from a fixed set of safe actions, then a quick reply, and only then an agent job running in its own process.
- **Team mode for large requests:** a planner splits the work, a prompt engineer briefs each specialist, specialists run in parallel, and a reviewer sends weak parts back once.
- **Small-model reliability:** JSON-schema structured outputs, worked examples per agent, per-task tool filtering (at most 16 tools inside a 6,144-token context) and `wb eval`, which scores real tasks after every change.
- **Local first, cloud by capability:** an optional cloud model does the thinking; every feature asks the provider what it can do and falls back to a local route.
- **Connectors:** MCP client over stdio and HTTP. 11 agents, 100+ tools, 382 automated tests.

Flows: `docs/ARCHITECTURE.md`. Decisions and what each fix changed: `docs/CHANGELOG.md`. Known limits: `docs/PROJECT_REPORT.md` section 6.

## Start (every day) - one file
Double-click **`start.bat`**. That is all, every day.
- First run on a new PC it installs what is missing by itself: Python libraries, Ollama, ffmpeg, the AI models (several GB, one time),
  the browser engine. Then it starts the floating mic + the web page. Later runs: a few seconds of checks. At the end it prints
  **Optional parts** (cloud brain, ComfyUI, real motion, image model, neural voice) with the exact command for anything missing.
- Close the mic pill to quit. After an update: just start it again.
- No unzipping needed for updates in this folder; the .zip files are backups / for another PC (unzip there, double-click start.bat).

| Optional file | What |
|---|---|
| `eval.bat` | self-evaluation: real test tasks scored automatically (run after updates) |
| `selftest.bat` | checks mic, speech, typing, background clicks on this PC |
| `install.bat` | extras for a new PC: GPU speech libraries, neural voice, ComfyUI (images/video, ~5 GB) |
| `comfyui.bat` | open ComfyUI once to install an image model (Manager) |

## Ask it to set itself up (no commands needed)
- "github connect kar do, token ghp_..." / "notion connect karo" / "kaun kaun se connectors hain?" -> it adds the connector, or tells
  you which key it needs and where to get it.
- "ye skills add karo: https://github.com/anthropics/skills" -> it installs the skill packs from the link.
- "ek skill bana do: jab main X kahun to Y karna" -> it writes a new skill pack and uses it from then on.

## What to say (any language: English, Urdu, Hindi, Hinglish)
In the web page, **💡 Examples** shows ready prompts for all of these: press Use, change the details, Send.
**🎙 Type by voice** (next to 📎): speak, your words are typed into the box (not sent); edit, attach files, then Send. The big 🎤 mic = voice note that sends by itself.
| You say | What happens | Speed |
|---|---|---|
| "next gaana lagao", "awaz badhao", "gaana roko", "liked songs lagao", "wifi settings kholo", "notepad kholo", "time kya hai" | instant skill, no AI model | milliseconds |
| a new short PC command ("bluetooth settings kholo", "track badlo") | the model writes a skill once (1-4 s), runs it, saves it; next time instant | 1-4 s first time |
| "is video ko beautiful edit karo" + 📎 clip (no times) | watches the whole video, picks the best moment, 9:16, captions, animated title, zoom/flash on the peak; tells you 2 other good moments | ~1 min |
| "edit karo, sirf action clips, 1.5 min" + 📎 gameplay | `make_montage`: the connected model looks at every second (Gemini: the whole video; any other model or the local one: one frame per second in sheets), keeps EVERY kill/fight in order, cuts buy phase / death cam / round end (screen text checked on the PC), flash + zoom on kills, title | ~1-2 min + analysis |
| "meri photo ko cartoon bana ke video mein dalo, react kare" | `add_reactions`: your photo cut out + styled (gaming/cartoon/comic), at the side, pops + reaction words on every kill (`make_avatar` for new poses when an image model is available) | ~20 s after the first setup |
| "isko upload ready bana do" | `publish_pack`: thumbnail, 3 titles, description with chapters, tags, pinned comment in exports/<name>_publish/ | ~30 s |
| "ek animated movie banao, 5 parts: ..." | `make_story`: outline for the whole story, character sheets, a director's storyboard per part (shot, angle, camera move, mood), animated / anime / realistic look, narration in your language; each part arrives as soon as it is ready and the next one starts by itself. REAL motion (people, hands, camera move) with Gemini Omni (paid tier) or local Wan 2.2 (`wb setup --wan`), else a camera move on the still | minutes per part |
| "fal key laga do: ..." then "ek action movie banao ..." | every shot becomes a REAL 5-10 s action clip (Seedance / Kling via fal.ai; `wb video set KEY`); fights and chases flow shot to shot; ~$1.5-3 per shot | minutes per part |
| "aaj ki taza khabar ...", "latest price of ...", "kal ka score" | `live_search`: fresh Google results (through Gemini) + dated news, newest first, with sources and the fetch time; pages read live, not from cache | seconds |
| a new chat (+ New chat / 💬 Chats) | every chat is separate: a video chat never mixes with a cooking chat | - |
| "poori video edit karo, cut mat karo, gaming style" + 📎 clip | `edit_full`: the WHOLE video in one sequence, colour grade, zoom/flash on the action, animated title, captions; same shape (9:16 / face only if you ask) | ~2-3x video length |
| "gemini laga do, key AIza..." (or the portal's **Connect** tab, or `wb cloud set gemini` + `wb cloud key KEY`) | the brain becomes Gemini / OpenAI / Groq / OpenRouter / HF / your own server (model list, 'auto' = best that works for your key); what that provider can do (speech-to-text, images, video understanding, live search, motion) is used automatically, the rest runs locally; `wb cloud off` = local again | seconds |
| "last 15 sec ka short banao" | exactly the end of the video, same effects | ~1 min |
| "yeh video urdu mein dub karo" + clip or link | download (any site) → transcribe → natural Urdu script → neural voice | ~3x video length |
| "is video pe meri script laga do: ..." | `narrate_script`: your script word for word, `[0:12]` lines at that time | seconds |
| "meri photo commentary ke liye lagao" | your saved face (gallery/me) as a ringed circle that bobs while someone talks | seconds |
| "thumbnail banao: ..." | `generate_image` through ComfyUI (needs one SDXL model installed once) | 20-60 s |
| "review my LinkedIn profile", research, writing, code | the right agent with tools (web, screen, agent browser) | 10 s - minutes |
| "is site se saare products ke naam aur price nikaal ke Excel bana do: <url>" | `extract_data`: a table from any site (JavaScript sites too), saved as CSV in exports/ | 15-60 s |
| "is website ke docs mein X dhoondo: <url>" | `crawl_site`: reads the site's relevant pages | seconds |
| a big multi-part request ("research X, then compare, and finally write a guide") | TEAM: planner splits it, a prompt engineer briefs each specialist, they work in parallel, a reviewer checks and sends weak parts back once | minutes |

Apps open **in the background**: if an app grabs focus it is minimised and your window gets the focus back. Website work happens
in the separate agent browser; your mouse and keyboard are not used.

## Connectors (Gmail, GitHub, Notion, Playwright... via MCP)
Any MCP server becomes a tool for every agent. `python -m workbench.cli mcp presets` lists 17 ready-made ones (free ones first, then the ones needing your key, with where to get it). Examples (Node.js / `npx` is already on this PC; fetch/git/time/elevenlabs need `pip install uv`):
```
python -m workbench.cli mcp preset github GITHUB_PERSONAL_ACCESS_TOKEN=ghp_your_token
python -m workbench.cli mcp preset notion NOTION_TOKEN=ntn_your_token
python -m workbench.cli mcp preset playwright
python -m workbench.cli mcp preset filesystem
python -m workbench.cli mcp refresh        (starts each server once and lists its tools)
```
Any other server: `python -m workbench.cli mcp add NAME -- npx -y <package>` or a hosted one:
`python -m workbench.cli mcp add NAME --url https://.../mcp --header "Authorization=Bearer xyz"`. Then just ask:
"GitHub pe meri repos ki list do", "Notion mein aaj ka note banao". `mcp list` / `mcp remove NAME` manage them.

## Skill packs (expert methods, Claude format)
15 built-in packs in `skills/` (Shorts editing, thumbnails, YouTube SEO, dubbing, commentary scripts, research reports, product
comparison, data analysis, Word/Excel/PDF/PowerPoint, emails, notes, code review, assignments, social media, PC troubleshooting).
The right one is used automatically. Add Claude skills from GitHub: download the repo as .zip, then
`python -m workbench.cli packs import C:\path\skills.zip`. `packs list` / `packs remove NAME`.

## Clicking anything in any app
Apps whose buttons Windows cannot "see" (Spotify, Discord, games, custom-drawn apps): the assistant reads the window in the
background (OCR + shape detection), clicks by the button's text without any AI model, or lets the vision model pick an icon.
Your mouse and keyboard are never used.

## Where your files are
Web page → **Files** tab: Exports (finished, ready to post), Edits (work in progress), Uploads (your 📎 files), Downloads, Your photos, Images. Each file: View / Download / Show (opens Explorer). On disk: `data\workspace\...` (with the shared data folder: `E:\AIWorkbench\data\workspace`). New photo of you: attach it and say "yeh meri photo hai, gallery mein rakh lo".

## Models (not in this repo)
No model weights, recordings, photos, memory or keys are kept in git: they all live in `data\` (git-ignored; on this PC it links to `E:\AIWorkbench\data`), and cloud keys go in `.env` (also ignored).
- **Ollama models** (the local brain and vision model): pulled by `start.bat` on the first run, several GB, stored in Ollama's own models folder.
- **Kokoro voice** (`data\models\kokoro-v1.0.onnx`, 0.3 GB) and GPU speech libraries: `install.bat`.
- **ComfyUI and an SDXL checkpoint** (for images): `install.bat` sets up ComfyUI under `data\comfyui`, then install a checkpoint once through `comfyui.bat` → Manager.
- **Faster-whisper** (speech to text): downloaded on first use into the Hugging Face cache.

Start every day with `start.bat`. At the end it lists any optional part that is still missing, with the command to add it.

## First-time checklist
1. `install.bat` (or `python -m workbench.cli setup --all` for GPU speech, Kokoro voice, yt-dlp, ComfyUI).
2. `Workbench.bat`. In Permissions: tick the screens it may see; allow mouse & keyboard.
3. Agent browser: press **Agent browser**, sign in to LinkedIn/Upwork/Gmail once (or **Use my Chrome logins**).
4. ComfyUI images: run `comfyui.bat` once → Manager → Model Manager → install an SDXL checkpoint → close it.
5. `selftest.bat` → if anything fails, send `data\selftest.txt`.

## When something fails
- The task card shows the error. "Ollama ... could not be started" = Ollama is not installed (https://ollama.com).
- `wb setup ...` prints a live status line and, on failure, the last output lines + the reason (disk full, no internet, file in use).
- Known problems and what is not verified yet: `docs/PROJECT_REPORT.md` section 6.

## Rules baked in
Fully authorised on your own PC (no confirmation walls; only your Permissions panel restricts). Missing tool → search the web, build it,
then do the task. Replies in the language you used. Many tasks at once. Never hijacks your mouse/keyboard.
