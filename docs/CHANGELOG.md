# Changelog: what changed and WHY (newest first)

## 0.36.2: `replace_reactor`: the user takes the reactor's place (real run on the GTA 6 reaction clip)
- **The complaints** (real): "is ladke ki jagah mera face lagao" -> add_reactions put a cut-out at the side twice; then team mode
  wrote its own scripts, made exports/avatar_reaction_replaced.mp4, and the reviewer still said "no files were written" (2/10).
- **Bug fixed**: `jobs.tool_facts` only counted results starting with wrote/downloaded/saved, so files made by `run_python`
  ("new files: exports/...") were invisible to the footer AND to the team reviewer. They now count.
- **`tools/reactor.py` / `replace_reactor(input)`** (shorts_editor; the reaction skill pack calls it):
  1. Understand first: the vision model (cloud brain or local) gets one frame per 2 s in batches of 8 and returns the reactor's
     face + head box, which way he looks and his mood, plus one line on what the video is. Template tracking fills the frames in
     between; a long miss = he left (hidden, never a made-up person). Without a vision model: OpenCV face detection.
     Measured: Haar alone found this streamer (cap, glasses, headphones) in 2-11% of samples and locked onto an eye; with the
     vision keyframes: 100%, following his head in every checked frame.
  2. Your face in his angles: `match_poses` asks the image model (provider `image`, else fal Nano Banana edit on the video key)
     for the user's photo in the reactor's facing + expression; no image model -> the photo, mirrored toward his side.
  3. Local swap (free): his head (cap, headphones, hair) is inpainted away on a small copy (above the chin only, so the user's
     head fades into his neck and shirt), the user's head goes on at the same place/size, colours matched to the room twice a
     second, bobbing with the voice, popping on the big moments. Same size, length and audio; a before|after check image.
  4. Hosted (fal key): his region in 10 s chunks through Wan 2.2 Animate Replace, pasted back (content untouched).
- Real run (608x1080, 118 s, 60 fps source frames 3540): ~2-3 min on the PC, reactor found 100%, cap and headphones gone.
  Honest: the local face is a still photo (no lip-sync, soft edges); the hosted swap and the AI poses are tested with fakes
  only (Gemini image quota is 0 on the free key, no fal key set).

## 0.36.1: reaction videos: replace the reactor, never a side avatar
- **The complaint**: "itni gandi avatar side pe lagane ka kya faida": for a reaction video the user wants to BE the person
  reacting (same spot, size, moves, lip-sync, lighting), not a cut-out at the side.
- **Skill pack `reaction-video-editing`** (skills/): the rule, a 6-step method (watch whole video -> webcam box or full frame ->
  prompt -> 5-10 s chunks with overlap -> lip-sync with the user's voice -> 9:16 finish) and an honest status line.
  **`prompts.md`** in the pack: editing terms (jump cut, punch-in, J/L cut, mask, tracking, compositing, relight, face swap vs
  character swap vs motion transfer), engines (MiniMax Recast, Wan 2.2 Animate Replace, Kling O3 Edit; Motion Control / Act-Two
  are NOT replacement), and 10 prompts: the user's replacement prompt completed (leaves frame / hidden, several people,
  identity lock), webcam box, full frame, face only, lip-sync pass, blend fix, chunking, the reaction edit rhythm, 16:9 -> 9:16
  without split screen, a QA check, and a negative prompt.
- shorts_editor: a person reacting on screen -> replace them and open the pack; add_reactions stays for gameplay / when asked.
  (Prompt trimmed elsewhere to stay under the 4.5k-token budget.)
- Not built yet: the `replace_reactor` tool itself (plan in docs/AVATAR_VIDEO_PLAN.md section 6). Tests: pack chosen for the
  right words, prompt library present, commentary-script still picked for scripts.

## 0.36.0: real montages (every kill, dead time cut); Gemini watches the video; cloud tasks in parallel
- **The complaint** (real): a 5-min Valorant clip, "edit it, short clips, 1.5 min" -> the result had 2 kills and the post-round
  screen. Cause: no tool made a montage. make_short keeps ONE window, edit_full keeps EVERYTHING, and the local signals (motion +
  loudness + 3 frames per candidate) cannot tell a kill from walking around.
- **`video_brain.py`**: Gemini watches the WHOLE video (Files API upload of a 360p/10 fps proxy with the audio, 1 frame per
  second on Google's side) and returns every action moment (start, end, kill times, kills, label, hype) and every dead stretch
  (buy phase, walking, death cam, spectating, round end). The upload is deleted afterwards; the result is cached per video.
  Strongest model first (4-carbon ... flash-latest), "busy" retried, up to 7 min, then the light model. Real run: 9 moments,
  13 kills, 9 dead stretches found in the 300 s clip.
- **`make_montage`** (new tool, first in shorts_editor): plans the cuts (build-up before each fight, ~0.6 s after the last kill,
  never into a dead stretch, close fights merged, weakest dropped to fit the length, order kept, no padding with junk), then
  **reads the screen text of every kept second** on this PC (RapidOCR: BUY PHASE, ROUND WIN, SPECTATING, VICTORY... are cut,
  because the model's times can be a few seconds off: 3 of 13 checked frames showed BUY PHASE with the light model), and renders
  in ONE ffmpeg pass: flash on each cut, zoom punch on each kill, gaming grade, title, loudnorm. Real: 78 s montage, 13 of 13
  kills, render 66 s. ffmpeg 8 dropped `-filter_complex_script`: `-/filter_complex FILE` with a fallback.
  Without a Gemini key it uses the motion+sound peaks and says so.
- **Prompts**: shorts_editor rewritten (2.5k chars): montage is the default for gameplay ("edit/clip this", "best parts",
  "action only", "kills", "1.5 min", "trending", "short clips mein", "cut ki baat nai"); make_short only for ONE moment;
  edit_full only for "full video / no cuts". New examples (incl. the exact follow-up from the real chat) and the Shorts skill pack
  updated the same way.
- **Montage sees every round** (real: the late rounds with the user's kills were missed): the video is analysed in overlapping
  75 s windows at 2 fps (`videoMetadata` start/end/fps) PLUS one whole-video pass, all at the same time, merged; loud gunfire
  that nobody reported is looked at again at 4 fps. Only the recording player's own plays (spectating, deaths, replays dropped).
  Busy/over-quota models are skipped by the other windows (429: 1 h, busy: 10 min); max 2.5 min waiting for a strong model.
- **Accurate speech-to-text** (`stt_cloud.py`, `voice.stt: auto|cloud|local`): with Gemini connected, the mic, captions and dubs
  are transcribed by Gemini (16 kHz Opus inline, the right script per language, mixed speech kept, nothing stored); local Whisper
  is the fallback. NOT verified with the user's real voice yet (a synthetic test voice was too poor to judge).
- **Chrome opens straight into a profile** (real: 11 profiles -> the "Who is using Chrome?" picker every time): open_app('chrome')
  and open_url start Chrome with `--profile-directory` = the profile named in the request ("work", "abuzar", an email),
  `computer.chrome_profile`, or the one used last (`chrome_profile.pick_profile`). Real: example.com opened directly.
- **Stale screen answers** (real: look_at_screen(region=...) / look_at_screen() failed and the model answered from old
  screenshots): `base.fit_args` drops unknown arguments and fills a missing `question` for EVERY tool; new FRESH rule: look again
  in this task, never answer about the screen from older results or [CONTEXT].
- **publish_pack** (new): exports/<name>_publish/ = video + 1280x720 thumbnail from the best kill frame with big hook text +
  upload.md / metadata.json: 3 titles, description with YouTube-valid chapters (from the montage's moments.json), tags, hashtags,
  pinned comment, Shorts caption. Never uploads.
- **make_story** (new): AI story series in parts that continue (story.json bible with fixed character looks; recap + cliffhanger),
  scenes with narration in the user's language + image prompts, images from Gemini -> ComfyUI -> designed cards, Ken Burns +
  subtitles + neural voice (narrate_script). Real: a 4-scene Urdu part in 37 s; Gemini image models answered 429 (image generation
  is not in this key's free tier), so the images were cards.
- **run_python** (new): the assistant writes and runs a Python script in the workspace when no tool fits (needs the 'Build and run
  its own tools' permission). Strong cloud models see ALL their tools (no 16-tool cap) and get STRONG_GUIDE (capabilities +
  understand -> plan -> act -> verify -> reply). Small local models keep the compact prompts (shorts_editor prompt cut to 1.9k
  chars, tool descriptions to 240 chars; the 4.5k-token budget test passes).

- **Real action movies through a HOSTED video engine** (the user can use hosted services; researched what AI film creators use in
  2026: Seedance 2.0/2.5, Kling 3/4, Veo 3.1, Gemini Omni; character sheets -> 5-15 s clips per shot -> voice/music -> edit):
  `videogen.hosted_clip` = fal.ai queue API (one key, 1500+ models; submit -> poll -> download; image as a data URI; options a model
  rejects are dropped and retried). Presets checked on fal.ai: seedance-2.0 (bytedance/seedance-2.0/image-to-video, start + end
  frame, ~$0.30/s at 720p), seedance-2.5, kling-3 (fal-ai/kling-video/o3/standard/image-to-video); any fal model id works (Kling 4.0
  API is "coming soon" on fal). `animate()` order: hosted engine -> provider (Gemini Omni) -> local Wan 2.2 -> camera move.
  Storyboard for action: 2-4 timed physical BEATS per shot, "continues" = the shot starts from the previous clip's LAST FRAME so a fight
  or chase flows instead of jumping, shots >= 5 s when an engine is on. Setup: Connect tab "Video engine", by chat ("fal key laga do
  ..." -> tool video_engine), or `wb video set KEY [model]` / presets / audio on|off / off. NOT run for real yet (no fal key).

- **🎙 Type by voice** (new button next to 📎 in the web page): speak and your words are TYPED into the message box at the cursor,
  phrase by phrase, and NOTHING is sent (even with "Send after voice" on); click again to stop (the last phrase is finished first),
  then edit, attach clips/files and press Send. The spoken language is kept for that message. The old mic (voice note that sends)
  is unchanged. Checked in a real browser with a simulated transcript (the browser pane has no microphone): 2 phrases typed,
  language kept, 0 messages sent.

- **Montage follows your guidance**: make_montage(focus=..., skip=...): moments whose description matches what you asked for
  ("sheriff kills, clutch, A site") are kept first (+8 per matching word), moments you do not want ("pistol round, deaths") are left
  out; the result says which focus/skip it followed. The editor passes your words; 2 new Examples (guided montage, guided full edit).

- **💡 Examples** button + tab in the portal: 29 ready prompts in 8 groups (animated movie, kids cartoon, anime, realistic drama,
  horror, continue a series; montage, Short, best/last seconds, full edit; reacting avatar, commentary; publish pack, thumbnail;
  dub, own script; news, prices, research; Liked Songs, apps, batch code; Gemini, connectors, skills, repo catalog). Use = puts it
  in the message box to edit and send (never sends by itself), Copy = clipboard. Checked in a real browser.
- `win_key`: F1-F12, letters and digits; a Ctrl/Alt/Shift combo now gets a clear message (cannot be sent in the background; use
  press_keys or open_url) instead of "unknown key" (real run: the agent tried control+l and f6 in Chrome).

- **Routing bug (since 0.33)**: the agent loader silently kept only the FIRST 20 trigger words, so every trigger added to the video
  editor later (montage, gameplay, highlights, kills, story...) was ignored (montage only worked thanks to the attached-file boost).
  Cap raised to 60 (duplicates removed); story-video triggers made specific ("ai story", "animated movie", "kahani video") and the
  writer got "short story / kahani likho / poem", so a TEXT story goes to the writer and a story VIDEO to the editor (checked on 14
  real phrasings).
- **Prompts**: coder + toolsmith have run_python in their core tools with a "test what you write, show the real output" rule;
  computer_operator uses run_python for file jobs; budgets re-checked (every agent < 4.5k tokens).
- **start.bat**: UTF-8 console (Urdu/symbols crashed prints on the Windows code page), Python >= 3.10 check, shortcuts
  `start.bat wan` (real-motion models), `start.bat extras` (GPU speech, neural voice, ComfyUI), `start.bat check` (no start);
  ends with the brain + "Optional parts" table. Run on the PC: all 5 steps OK.

- **Every feature with every LLM** (not only Gemini): providers declare capabilities (chat, tools, vision, frames, video, stt, image,
  search, motion) and features ask `providers.get(cfg).can(...)`, then fall back locally. New: video understanding from FRAME SHEETS
  for any vision model (OpenAI, Groq, OpenRouter, HF, custom, or the local vision model): 1 frame per second, each stamped with its
  second, 16 per sheet, read in parallel (`video_brain.analyse_frames` / `analyse_best`); OpenAI + Groq speech-to-text through
  /audio/transcriptions (Whisper; segments with times); OpenAI images (gpt-image-1); story images and motion go through the provider.
  Every provider is usable right after connecting (a default model) and "auto" picks the best model that answers for ANY provider
  (its own model list), the Connect tab shows what each provider can do.
- **Setup review**: `wb ready` with a cloud brain for every task downloads only the small offline model, prints the brain and an
  "Optional parts" table (cloud brain, ComfyUI, real motion, image model, neural voice) with the command for each missing part.
- **Docs review**: README, SETUP.md (start.bat is THE launcher, cloud brain section, right parallel numbers), ARCHITECTURE (brain +
  providers, sessions), PROJECT_REPORT (verified vs not, Gemini free-tier limits, next steps), CLAUDE.md = AGENTS.md (provider rule,
  sessions, test count) brought up to date.

- **Real motion in story shots** (complaint: "it is a picture, nothing moves, no hands"): `videogen.py` turns each shot's image into a
  real video clip and `make_story` uses it (motion=true): 1) Gemini Omni Flash (Interactions API, image-to-video + up to 5 character
  references, 3-15 s) - measured on the user's key: 429 "limit 0 requests per day on Free Tier", so it needs the PAID tier; it is
  then skipped for an hour; 2) Wan 2.2 TI2V 5B in the local ComfyUI (built-in Wan22ImageToVideoLatent node in ComfyUI 0.45,
  480x832, 4n+1 frames, KSampler uni_pc/simple, SaveVideo mp4); models 18 GB via the new `wb setup --wan` (resumable; files checked
  on Hugging Face: 10.0 / 6.74 / 1.41 GB; not part of --all); 3) the still with a camera move. Motion prompts follow Google's
  Omni guide (continuous single shot, body/hands/face act, camera move, moving atmosphere). NOT verified yet: no paid tier, Wan
  models not downloaded.
- **repo_catalog** (tool, generalist + shorts_editor): the 34 open-source projects the user collected (Wan 2.2, ComfyUI, MotionCanvas,
  Motion Mirror, Open Genjutsu, LivePortrait, MuseTalk, EchoMimic, Vidify, Nosi, OpenMotion, OpenAgent, OpenClaw, Hermes, Nanobot,
  OpenHands, Open WebUI, LangGraph, PydanticAI, Letta, CrewAI, AutoGen, Open Interpreter, MCP/skill catalogs, Composio, n8n, Browser
  Use...) with what each does, whether it fits 8 GB, and how it is used HERE (built-in / setup / planned / skills / connector / idea /
  cloud-gpu), so the assistant picks the right engine instead of saying "impossible".

- **Separate chats** (`sessions.py`, portal Chats tab + "💬 <chat>" button; "+ New chat" makes a NEW chat, the old one stays):
  every job carries its session; follow-up history, the quick chat's memory and the feed show only the open chat (a video chat
  never mixes with a cooking chat); chats are named after their first message, can be renamed/deleted; the floating mic uses
  the open chat (shared prefs). Checked in a real browser: new chat = empty feed, switching back restores the 25 messages.
- **Movies in parts, delivered one by one**: the story bible now has an OUTLINE (one beat per part: want, obstacle, rising stakes,
  midpoint twist, climax, ending) and STORY_CRAFT rules (show don't tell, specific local details, every part a mini-arc +
  cliffhanger, the last part a real ending); each call makes ONE part and hands it over, then queues the next part as its own task
  in the same chat (`queue_next`), so a 6-part movie arrives part by part with few tokens per step. Animated look: the style now
  comes FIRST in the image prompt (image models weigh the start most; the first test came out semi-realistic). Real: a 4-shot
  animated Urdu part with 4 character sheets (free Flux), neural voice, 24 s, in 402 s (mostly the free image rate limit).
- **Live data, never stale**: web pages were cached 12 h for everything (old answers for news/prices). Now requests with live words
  (latest, today, news, price, score, aaj, abhi, taza, khabar...) search only recent results (last week, widened to a month) and
  read pages fresh. New `live_search` tool (researcher + generalist): Gemini + Google Search grounding (sources ONLY from
  groundingMetadata; today's date in the prompt) and a dated news search (newest first) at the same time, stamped "fetched live".
  Real: today's Pakistan-Sri Lanka result came back in 1.7 s; the Gemini half answered 429 (free quota used up today) and says so.
- **Connectors as classes** (`providers.py`): Provider (OpenAI-compatible chat/tools/vision) -> Gemini (+ video, stt, image, search),
  OpenAI, Groq, OpenRouter, HuggingFace, Custom; `providers.active(cfg).can("video")` instead of name checks (montage and speech
  use it; `wb cloud status` lists the capabilities). Adding a service = one subclass.

- **Cinematic stories with animated or real-looking characters** (researched on GitHub: ViMax (HKU), the MIT
  `cinematic-video-prompt` skill, `ai-shortfilm-prompts`, Google Veo / Kling prompt guides): `cinema.py` holds the method -
  one prompt formula ([shot + angle], [character + FIXED look], [action], [setting/time], [lighting], [style + colour], [mood],
  [lens], no text), mood -> lighting/colour tables, looks (animated 3D, anime, realistic 35mm, comic; `pick_look` from the
  story), director rules, and `move_filter` = the shot's ONE camera move rendered for real (push in, pull out, pan, tilt).
  `make_story` now: series bible with a look and fixed character descriptions + seeds, CHARACTER SHEETS first (reused as
  references), a director's storyboard per part (shot/angle/move/mood per shot, saved as part<N>_storyboard.md), images
  Gemini (with the sheets as references) -> free Pollinations Flux (no key; waits out its 1-image-per-45-s limit; unlimited
  with a free 'pollen' key) -> ComfyUI -> card.
- Imported from GitHub with the app's own skillpack_import: cinematic-video-prompt (+ character-sheet-lite, oriental-scene-lite)
  and shortfilm-prompt; new built-in pack skills/cinematic-story (the method in short English). The SKILL.md reader now accepts
  a malformed YAML header (the cinematic pack's description has an unquoted ':' and was silently skipped).

- **Your photo as a reacting avatar** (`tools/avatar.py`): `make_avatar` cuts the person out of the photo (rembg u2netp, local CPU,
  one-time ~5 min install, then 0.3 s) and styles it (gaming = cartoon + neon outline, cartoon, comic, real); with an image model
  (Gemini image editing when the key's quota allows, else ComfyUI) it also makes NEW poses/expressions of the same person
  (shocked, laughing, pointing, facepalm...). Saved in gallery/me/avatars/ (the real photo stays the default face).
  `add_reactions` puts it at the side of a video and makes it REACT on every kill (the montage's moments.json): pop + bounce,
  shake on multi-kills, a reaction word (EZ, DOUBLE!, CLUTCH!, ACE!!), a different pose per reaction when there are several,
  breathing in between. Real: the user's photo -> gaming avatar, 7 reactions on the 58 s montage, rendered in 16 s.
  Talking-head animation (LivePortrait, ~4 GB VRAM) is a possible next step; it needs its own install.
- Montage robustness: a window Gemini could not look at (busy) no longer throws away the others (filled with motion+sound);
  the length is planned with headroom, then the screen check, then trimmed to the length (a run ended at 59 s of 90 before).
- shorts_editor no longer lists `video_vertical` (make_short / make_montage vertical=true cover it; the tool still exists) to stay
  inside the 4.5k-token budget of the small local models.

- **Parallel with the cloud**: when a cloud model does every task, `cloud.slots`: 12 tasks at once (`jobs.cloud_parallel`, was 6)
  and 6 team specialists (`team.cloud_parallel`, was 3); also used for parallel page reading. Local stays GPU-safe.

## 0.35.0: when the cloud is connected, it really does the work (GPU free); pick models from a list
- **"I selected Gemini, it still uses the GPU"** (real): 1) jobs started before the switch keep their old code and ran the local
  qwen3.8:27b for 20+ min (stop and resend them after switching); 2) the app pre-loaded the local model into VRAM at start. Now,
  with the cloud on for every task: no local warm-up (`Ollama.warm_once` skips), and connecting frees the GPU (`cloud.free_gpu`
  unloads Ollama's models). Speech-to-text (Whisper) and video rendering (ffmpeg/NVENC) still use the GPU: they are local by nature.
- **Best model**: `cloud.BEST` ranks the provider's models (Gemini: 4-carbon, 4-hydrogen, 4-argon, 3.8-flash, 3.7-flash,
  flash-latest, flash-lite-latest). "auto" (default in the portal, `wb cloud best`, or the chat tool with no model) tries them all
  at once and keeps the strongest that answers for YOUR key; when the chosen one is later busy / over quota, each call steps down
  the same list at once. Real run: the 4.x models were over the free quota or busy, flash-latest answered in 1.5 s.
- **No typing model ids**: the portal's model box is a dropdown filled from the provider's real list for your key (24 Gemini chat
  models; image/voice/embedding/agent models filtered out; suggestions before a key is saved). CLI: `wb cloud models` prints a
  numbered list, `wb cloud model 2` / `wb cloud model flash lite` / `wb cloud model auto`. By chat: "gemini 4 carbon pe switch karo"
  -> `cloud_model` resolves loose names (`cloud.resolve_model`: number, words, typos).

## 0.34.1: Connect tab in the portal
- New **Connect** tab (and a "Connect" button at the top) in the web portal, for everything that used to need chat or `wb ...`
  commands: **Brain** cards (Local / Gemini / OpenAI / Groq / OpenRouter / Hugging Face / own server) -> paste key, model,
  "every task" or "only hard tasks", **Connect & test** (makes one real call and shows the answer and time); **services**
  (the 17 connector presets with their key box and where to get the key, Connect / Remove, plus any custom MCP command or URL);
  **skill packs** (import from a GitHub link or folder, list). API: GET/POST `/api/connect` (uses the same tools as the chat;
  keys are never sent back to the page). Checked in a real browser: tab renders, Gemini card opens, no console errors.
- **Tested with a real Gemini key** (new "auth key" type, AQ...; Bearer works on the OpenAI-compatible endpoint): plain answer 8.8 s,
  tool call 2.8 s + follow-up 3.7 s ("agla gaana lagao" -> media_key next). Two fixes from that run: Gemini 3+ returns a
  `thought_signature` with each tool call that MUST be sent back on the next turn (now kept in `extra_content` both ways), and the big
  models were often busy (503 "high demand" or no answer in 45 s; gemini-4-carbon was over the free-tier quota), so a busy / over-quota
  / retired model now hands over at once to gemini-flash-latest, then gemini-flash-lite-latest (~2 s), 40 s per try.
- Job cards now show the model that really answered (`cloud.shown`: "gemini/gemini-flash-latest"); before, a Gemini answer was
  labelled qwen3.5:4b, so it looked as if Ollama was still used. Jobs started BEFORE the switch keep running on the old code
  (seen on the PC: 4 jobs from before it ran qwen3.8:27b for 20+ min); restart start.bat after switching.
- Tests can no longer read the user's real data/memory/cloud.json (a bare Config() test called Gemini with the real key).

## 0.34.0: cloud brain option (Gemini, OpenAI, Groq...); complaints are never answered by a canned skill
- **Cloud / self-hosted models** (`cloud.py`, `wb cloud ...`, Permissions tab "Brain (model)", or by chat: "gemini laga do, key AIza..."
  -> tool `cloud_model`). One OpenAI-compatible adapter covers Gemini (free key at aistudio.google.com/apikey), OpenAI (API key, not
  ChatGPT Plus), Groq (free, very fast), OpenRouter, Hugging Face and any own server (LM Studio, vLLM, llama.cpp). It converts
  Ollama-style messages (images, tool calls, tool results) both ways, so the agent loop, team mode, vision and every tool work
  unchanged; tools still run on THIS PC (apps, files, browser, video). `use_for: all` (every call) or `big` (main/quality tiers and
  team; quick chat stays local). If the internet/provider fails, calls fall back to the local model when it is installed. The key is
  stored in data/memory/cloud.json on this PC (or the provider's env var, e.g. GEMINI_API_KEY). Not tested with a real key yet.
- **"nai hoa play" got "Waise bhi chalti hai?"** (real chat): the skill builder had turned complaints into saved skills that
  replied with fixed text, and one wrong 'Liked Songs' run was saved as working. Now `skills.is_complaint` (nai/nahi/not ... hua/chali/
  play/working) skips instant AND saved skills, the builder never saves a complaint, and the agent gets the hint "the previous
  action did NOT work: look at the real state, use another method, verify". The wrong saved skills were removed (backup
  data/memory/skills.json.bak). Typos like "play liked aong playlist" still reach the verified Liked Songs skill.
- **Ollama 500 "no user query found in messages"** (qwen3.8:27b after several tool turns, real run): retried once with a user
  turn "Continue with the task above".

## 0.33.0: it renders the video itself; Liked Songs really plays; fewer wrong guesses
- **"I can't render, use CapCut" (real chat)**: the request "[file: ...Valorant...mp4] edit this beautifully animated, like gaming,
  don't cut between clips" went to `gaming_creative` (an ideas agent with NO video tools: 'gaming' tied with 'clips'), so the model
  said it was text-only. Fixes: the router gives `shorts_editor` +5 when the task carries a video/audio file; more triggers
  (animated, montage, render, sequence, gameplay, edit karo...); a base rule "you are NOT text-only"; a loop nudge (`CANT`) that
  catches "I can't render / use CapCut" when a tool could do it and sends the model back to its tools.
- **New tool `edit_full`**: the whole video kept in one sequence (no cuts): colour grade, sharpen, vignette, zoom punches + flashes on
  the action peaks (`highlights.peak_times`), animated title, captions (unclear speech kept as subtitles), loudnorm -14 LUFS, optional
  face overlay; NVENC when available. Real run on the PC: the 5-minute 1080p60 Valorant clip -> exports/..._edited.mp4 (300 s kept).
- **Options only when YOU asked**: in that run the model turned on 9:16 + the talking face unasked (9:16 cut off the scoreboard).
  `Ctx.task` now carries your own words; `edit_full`/`make_short` only go vertical or add the face when the request says so.
- **Liked Songs really plays** (real test failed before: the vision click did nothing and Spotify stole the focus): the big green
  Play button is found by its colour (no model, exact), clicked with a posted message (mouse untouched), polled for up to 25 s
  (a cold start draws the page only after ~14 s, measured), then verified (playing AND the song changed). Focus hand-back now matches
  the window by program name (Spotify's title is the song) and uses `screen.give_focus` (AttachThreadInput), because Windows refuses
  a plain SetForegroundWindow from a background process. Real runs: warm 8 s, cold start 22 s, your window stayed in front.
- `save_skill` accepts messy steps from the model (JSON followed by text crashed with "Extra data").
- Spotify and other apps are found by program name too (`screen._win`), apps opened in the background are sent behind your window
  instead of minimised (minimised windows cannot be seen by the win_* tools).
- Voice: if Whisper detects a language you do not speak (Danish for Urdu, real), it re-runs with the best of
  `voice.allowed_languages` (ur, hi, en, pa, ar).
- Known: `edit_full` on a 5-minute 1080p60 clip took ~12 min (two encode passes); a single-pass render is the next speed-up.

## 0.32.0: it sets itself up by chat; one start.bat
- **Self-setup by chat** (`tools/self_manage.py`): `connector_presets`, `connector_add(preset, keys)` / custom command or URL (saves,
  starts once, lists the tools - or says exactly which key is missing and where to get it), `connector_remove`,
  `skillpack_import(github link or folder/zip, only=...)` (downloads the repo zip from codeload.github.com, installs every SKILL.md),
  `skillpack_create(name, description, instructions)` = the assistant writes a NEW pack itself (self-enhancement). Available to every
  agent (MANAGE) and shown only for setup requests (`SETUP_WORDS`: connect, connector, add skill, token, api key...); the instant
  skill builder skips setup requests. Real chats on the PC: "brave search connector add kar do" -> it found the preset and asked for
  BRAVE_API_KEY with the link (7.5 s); "Ek skill bana do: cricket score..." -> it created the pack cricket-live-score-tracker (3.9 s).
  Windows fix: the downloaded temp zip stayed open (mkstemp handle) and could not be deleted.
- **One start.bat**: Python (winget if missing) -> Python libraries (pip install -e .[all] only when an import fails) -> Ollama and ffmpeg
  (winget if missing) -> `wb ready` (starts Ollama, downloads missing models, installs the headless browser engine, checks ffmpeg) ->
  `wb app` (mic + web page). Workbench.bat just calls start.bat. Dry run on the PC: all 5 steps OK in seconds.
- `skillpack_read` no longer errors on a guessed file name (the model asked for 'reference.md'): it returns the pack's instructions
  and lists its real files (eval skillpack_seo failed on that, now passes).

## 0.31.0: famous connectors, Claude-format skill packs, the context fix, real PC tests
- **The biggest find - context overflow**: measured instructions + tool definitions per agent: generalist ~6.1k tokens, shorts_editor
  ~7.0k, computer_operator ~7.5k, i.e. LARGER than the whole num_ctx 6144 before the task even started, so the model silently lost
  the start of its instructions (a root cause of much "weak model" behaviour). It showed up as `wb eval` 6/6 -> 3/6 after adding
  skill packs + a connector. Fix (`ToolBox.schemas(allowed, task, hints)` / `relevant()`): each agent's first 8 YAML tools are its
  curated core (YAMLs reordered: shorts_editor = make_short, find_highlights, overlay_picture...), other tools only when the TASK names
  them or shares 3+ words with their description, eyes only for screen tasks, ChatGPT/library tools only when mentioned, a
  connector's tools only when it is named, max 16, descriptions trimmed. Now 2.3-4.2k tokens; eval back to 6/6 and faster
  (honesty task 35 s -> 7 s). A test fails if any agent goes over ~4.5k.
- **Connectors**: 17 researched presets with why/key/where-to-get-it (`wb mcp presets`): free - filesystem, memory,
  sequential-thinking, playwright, youtube (transcripts), context7 (library docs), fetch/git/time (need uv); accounts - github
  (official remote server, token), notion, slack, gmail, brave-search, firecrawl, elevenlabs (voices), stripe. `preset_spec` fills
  placeholders/keys and reports what is missing (incl. a missing npx/uvx). Hosted OAuth-only servers (Notion/Canva/Figma remote) are
  not supported yet - local token versions are used.
- **Connector tools are now ordinary tools** (`mcp_<server>__<tool>` with their real JSON schema, `native_tools`, ToolBox routes
  them): the 4B model looped on connectors_list when it had to use the generic connector_call; with direct tools it called
  context7 resolve-library-id -> query-docs and wrote a working yt-dlp script (17.9 s, real hosted server).
- **Skill packs** (`skillpacks.py`, Claude Agent Skills format: folder + SKILL.md with name/description frontmatter): 15 built-in packs
  in skills/ (youtube-shorts-editing, thumbnail-design, youtube-seo-metadata, video-dubbing, commentary-script, web-research-report,
  product-comparison, data-analysis, document-builder, email-writing, meeting-notes-summary, code-review, assignment-helper,
  social-media-content, windows-pc-troubleshooting), written for this assistant's real tools (a test checks every tool named).
  The best 1-2 packs for a task are injected (progressive disclosure, 1500 chars), `skillpack_read` opens the full pack/files,
  `wb packs list | import <folder|zip> | remove`. Generic words (make, file, write, urdu...) never pick a pack.
- **Real PC tests of things never verified**: background open + `win_click_element` in Notepad: Windows 11 Notepad ignores
  posted clicks, so the tool now checks whether anything changed (window picture or a new pop-up window of the app) and falls back
  to the window's OWN UI Automation element at that point (Desktop.from_point hit whatever window was on top - the app is behind the
  user's window on purpose) -> the File menu opened, mouse untouched, and focus handed back to the user's window. Found+fixed:
  background-opened apps were MINIMISED, which made every win_* tool fail ("window is minimised") -> they are now sent behind the
  user's window instead, and a minimised window is restored behind before capture. Self-built skill end to end: "volume thoda kam
  karo" designed by the model in 5.3 s, then instant in 0.27 s. UI server start: OK.
- `wb eval`: 8 tasks (+ connector_docs, skipped when context7 is not added; + skillpack_seo). All pass on the PC.

## 0.30.0: MCP connectors + vision detection of custom app buttons
- **MCP connectors** (`mcp_client.py`, `tools/connectors.py`): a dependency-free synchronous MCP client (JSON-RPC 2.0, protocol
  2025-06-18) for stdio servers (a command; `npx` resolved to npx.cmd on Windows; stdout log lines ignored; stderr kept for
  errors) and remote Streamable-HTTP servers (URL + headers, Mcp-Session-Id, JSON or SSE answers). Servers from config.yaml
  `mcp.servers` + data/memory/mcp_servers.json; one pooled connection per server per process; tool catalogue cached in
  data/cache/mcp_tools.json. Agent tools `connectors_list` / `connector_call` (wrong tool name -> "did you mean"); a short
  [CONNECTORS] menu is added to the instructions; connector tools are only SHOWN when a connector exists (fewer wrong choices).
  `wb mcp list | preset NAME [KEY=VALUE] | add NAME -- CMD ARGS | add NAME --url URL --header K=V | remove | refresh | call`.
  Presets: filesystem, github, playwright, notion, memory, fetch, time. Tested against a real stdio MCP server process and a
  mocked HTTP server; adding a real npm server from this session was blocked by the session's safety check (it downloads and runs
  a package), so the user adds one with `wb mcp preset ...` (README > Connectors).
- **Vision detection of custom UI** (`tools/vision_ui.py`, the OmniParser/UFO2 idea, light for 8 GB): background window capture ->
  RapidOCR text boxes + OpenCV contour shapes (button outlines around a label dropped) -> `win_click_element(window, target)`:
  visible text is matched directly (no model call), icons are picked by the vision model on numbered boxes (schema-forced), then
  a background PostMessage click. `win_find(window)` lists elements with coordinates (an EYES tool for every agent). Real read-only
  run on the user's 4K File Explorer: 154 elements in 4.4 s. `rapidocr-onnxruntime` added to the [computer]/[all] extras.
- **Eval caught a regression**: `wb eval` went 6/6 -> 5/6 (the generalist answered "Canberra" from memory despite "use the web";
  the honesty task wandered into connectors/screenshots). Fixes: loop nudge when a request asks for the web/a source and no web
  tool was used (`WANTS_WEB`), generalist prompt "research(question) FIRST", connector tools hidden when none exist. Back to 6/6.

## 0.29.0: what the best assistants do, adapted to a small local model
- **Research first** (web search, 2026 sources): open-source assistants/frameworks (OpenHands, Open Interpreter, Goose, smolagents,
  CrewAI, LangGraph, Microsoft UFO2 for Windows, browser-use, Crawl4AI/Firecrawl) and techniques for small models (structured
  outputs, task decomposition, few-shot tool examples, self-reflection, evaluation). Adopted what fits a 4-8B model on 8 GB:
- **Schema-constrained JSON** (`llm.chat_json`, `schema=` → Ollama `format` = JSON Schema): planner, prompt engineer (exactly one
  prompt per subtask id), reviewer, skill designer (actions are an enum: the model cannot invent an action) and the highlight vision
  check. Clients without schema support fall back to JSON mode; bad JSON → {} with safe defaults. Real planner call: complete plan in 8.9 s.
- **Local Firecrawl/Crawl4AI equivalents** (`tools/crawl.py`, on our Playwright pipeline, any country): `crawl_site(url, query,
  max_pages, path)` = same-site crawl, 4 pages in parallel, query-relevant links first, /index.html deduped; `extract_data(url,
  fields, many, save_csv)` = schema-forced extraction of rows (values only from the page, empty when missing) + CSV (utf-8-sig for
  Excel). Real: 12 products with exact prices/DPI/sensor from zahcomputers.pk in 15.6 s → exports/zah_mice.csv; Python docs crawl 2.1 s
  with the relevant page read second.
- **Few-shot examples** (`agents/examples/<agent>.md`, injected by `build_system`, outside the 4000-char prompt limit): correct-run
  traces for shorts_editor, researcher, computer_operator, writer, generalist, built from the real mistakes (wrong seconds, invented
  alternatives, "I'll check" without acting, writer refusing on gaps). A test checks every example only uses tools that agent has.
- **Self-evaluation**: `wb eval` / `eval.bat` runs evals/tasks.yaml (skill, web fact, table extraction to CSV, writer saves a file,
  "last N seconds" short, honesty about a file that does not exist) through the real assistant, checks tools/files/words/time, saves
  data/evals/<time>.json and compares with the last run. **First real run on the PC: 6/6.**
- Deep-review fixes: `Workbench.bat` contained a BELL byte (`\a` from "...\Scripts\activate.bat" written through a shell) so the
  venv line was broken; the control-byte test now also scans .bat, agents/*.md and evals/*.yaml. Crawl start URLs lost their trailing
  slash (relative links resolved to the wrong folder) - fixed with "fetch the real URL, normalise only for duplicates".

## 0.28.0: web research that actually gets answers
- **Why**: on the real task "3 best budget gaming mice in Pakistan under 10000 PKR, compare, write a Roman Urdu guide" the team scored 2/10: DuckDuckGo alone found nothing for many queries, the code asked ddgs for engines this version does not have ('bing', 'auto' - silently failing every time; v9.16 has duckduckgo, brave, startpage, yahoo, mojeek, wikipedia), shops blocked the bot user-agent, Daraz builds its pages with JavaScript (plain HTTP got a 541-char shell), Cloudflare walls (czone), and product specs/prices sit in tables, cards and short "Rs. 3,500" lines that text extraction dropped.
- `tools/web.py` rewritten: `search` asks all 5 engines in parallel and merges/dedupes, then a simplified query; `fetch_text` = browser headers + retry -> table-aware trafilatura + full-page text for listing pages -> `thin()` detects JavaScript shells (script-heavy HTML, little text) and bot walls -> an invisible headless Chromium (automation flag hidden, private-address guard on navigations, waits out a bot check briefly) -> 12-hour cache in data/cache/web; a page that only ever shows a bot check fails fast with a clear message.
- New tool **`research(question, queries, sources)`**: one call = 3 model-written phrasings + simplified query, searched in parallel, max 2 pages per site (no video/social), 6 pages read in parallel with a 45 s cap, only relevant passages returned (keyword/number/price scoring, price lines glued to their product, duplicates removed) with numbered [n] sources (up to 7000 chars; other tools stay 3500). On every agent that has web_search; the researcher calls it first.
- Team mode: the prompt engineer now tells specialists to use research() first; a planner subtask that only saves a file is folded into the subtask that writes it; PARTIAL RESULTS rule everywhere (hand back what was found with sources, mark the rest "not found", always produce the deliverable); the reviewer scores a deliverable with marked gaps 6-8 and a missing deliverable <= 3.
- Real re-runs of the same task: before 2/10 with no guide; after the web rewrite but before the team fixes 1/10 (researcher still used web_search, a "save" subtask, refused to write with incomplete data); after both: **8/10, exports/mouse_guide.md** with real local prices (e.g. Redragon M711 Rs 4,700) and gaps marked. Some specs in it still need checking: the small model labels guesses ("assumed") but still makes them.

## 0.27.0: team mode, learn-before playbooks, GPU encoding, best libraries
- **Team mode** (`orchestrator.py`): big or multi-part requests (>= `team.min_chars` 260 chars, or 2+ step words / "full, complete, research and write...") go to a PLANNER (2-5 subtasks with dependencies, existing specialists or NEW ad-hoc ones with a role) -> a PROMPT ENGINEER writes each specialist's instructions for small models (role, numbered steps, tools, output format, checks, forbidden) -> specialists run in parallel waves (`team.parallel` 3, each with its own ToolBox/Ctx) -> a REVIEWER scores 1-10 against the request with the tool facts as ground truth and sends weak subtasks back ONCE with a fix -> a SYNTHESIZER writes the answer from results only. Every model call is JSON-validated with a safe fallback (one subtask = the task; failed review/synth -> defaults), so team mode is never worse than one agent. The desktop operator is never a team member. UI shows `[s1 researcher]` on each step.
  - Real run ("research 3 mice under 10000 PKR, compare, write a Roman Urdu guide, save .md"): 1st try the planner gave "save the file" to the desktop operator (it used the camera) and one Ollama "token repeat limit" error killed the job -> planner rule (specialists save their own files), desktop agent excluded, every team call guarded, llm retries the repeat error once with repeat_penalty 1.25. 2nd try: done in 320 s, exports/mouse_guide.md, reviewer 2/10 because web search returned nothing for several queries and OLX/Daraz blocked or hid specs; the answer said so honestly instead of inventing prices.
- **Learn BEFORE the task** (`playbooks.py`): every run is recorded (agent, tool sequence that worked, or the error; team plan + reviewer score + problems); the next similar task (word overlap + similarity, no model) gets an [EXPERIENCE] block (what worked, what to avoid) in its instructions, and the planner sees past plans. Reviewer problems also become per-agent lessons.
- **GPU**: `video.encoder: auto` = h264_nvenc when the probe works (else x264); highlight analysis decodes video and audio in parallel and asks the vision model about candidates in parallel threads (Ollama serves them side by side). Measured: 15 s short 14.6 s; NVDEC/scale_cuda did not beat CPU decode for 64x36 analysis frames (decoder-bound ~700 fps), so analysis stays CPU-decoded.
- **Best libraries, auto-installed** (`deps.py`): BEST table (faster-whisper, kokoro-onnx, yt-dlp, PySceneDetect, OpenCV, Pillow, pyloudnorm, trafilatura, ddgs, pypdf, python-docx, openpyxl, pandas, matplotlib, plotly, RapidOCR, pywinauto...), `ensure()` installs on first use; tool `use_library(purpose)` for the toolsmith/coder.
- **Captions keep unclear speech** (`transcribe(..., keep_unclear=True)` for videos): noisy/shouted lines stay in the subtitles marked "(?)", never cut; only known silence hallucinations are dropped. Mic commands stay strict.
- **Pro audio**: finished shorts/dubs/narrations are loudness-normalised to -14 LUFS (YouTube) with ffmpeg loudnorm.
- **Stricter shared rules** (BASE_RULES): TRUTH (done only if a tool result shows it, copy names/numbers/times exactly), ERRORS (fix the pointed argument, max 2 retries, never just announce), prefer one high-level tool, use [EXPERIENCE].
- Empty files filled (workflows/__init__.py, tests/__init__.py); package `__version__` was 0.1.0 -> 0.27.0.

## 0.26.0: the editor watches the video; your face; animations; Files tab; expert agents
- **Smart moment picking** (`tools/highlights.py`, `find_highlights`, `make_short(auto=true)`): motion (64x36 grey frames at 4 fps) + loudness + sudden-sound spikes over the WHOLE video, best non-overlapping windows, then the vision model looks at 3 frames of each candidate (+2 extra) and rates/describes it; final rank 75 % vision, 25 % signal (motion alone ranked a buy-phase menu first on the real clip; the eyes rated a clutch 10/10). 5-minute 1080p clip: ~39 s. The editor reports the 2 alternatives and says honestly when footage is weak.
- **Animated edits** (`make_short` style='punchy', default): slow push-in, zoom punch + white flash on the peak second, fades, progress bar, title that slides/fades in (drawtext textfile, font size fitted to the title). Pure ffmpeg expressions (commas inside quoted expressions need no escaping).
- **Your face** (`tools/gallery.py`): gallery/me/ (photo + face crop + profile.json); `gallery_list`, `gallery_add`; `overlay_picture` with no picture uses the default face; circle with a white ring; animate='talk' bobs the bubble only while someone speaks (`speech_spans` from loudness), 'pop' pops in. Real clip: auto short 49 s + face bubble 3 s.
- **Folders + downloads**: workspace uploads/ (📎 now saves here), downloads/, edits/ (temp), exports/ (finished), gallery/, images/. `_in` finds a file by name in those folders when the agent gives the wrong folder. Web UI **Files** tab: every folder with View / Download (`/files/...?dl=1`, attachment, also for >20 MB streams) / Show in Explorer (`POST /api/files/open`, workspace only); the viewer got Download + Show in folder.
- **Real agent runs on the user's clip exposed 8B-model failures, each fixed in the tool, not only the prompt**: (1) weighted ranking let a 2/10 buy phase beat a 5/10 kill -> vision score decides, motion/sound only breaks ties, 4 extra candidates, "all weak" note; (2) it called make_short with no times -> the whole 300 s video -> no times on a long video now means auto; (3) picture='gallery/me' (a folder) and start/end from the 300 s source on a 15 s short -> overlay_picture resolves folders/'me' to the default face and ignores out-of-range times; (4) it ended with "I'll check the gallery" after an error -> loop nudge to act now; (5) it said the photo was added when no tool added it -> `make_short(face=true)` does it in the same call + loop nudge when a photo was asked and nothing added it; (6) it invented alternative moments -> make_short(auto) returns the real runners-up; every job answer gets a **"Done by the tools"** footer copied from the tool results (`jobs.tool_facts`). Final run: one make_short call, 249-264 s "flick shot", 9:16, captions, title, punchy, talking face, 146 s.
- **Expert agents**: all 11 prompts rewritten as domain experts with a method, a quality bar and an output format; shared rules: the user's language, never claim unshown results, finished files in exports/. shorts_editor: moment rules, 5 pipelines (short, commentary with a self-written script + narrate + talking face, dub, user's script, thumbnail), reply with alternatives + one improvement.

## 0.25.0: one app runs everything; reliable video edits; ComfyUI connector
- **Tasks failed with "Ollama is not running" / WinError 10061** (the Ollama app was closed). New `services.py`: `ensure_ollama` starts `ollama app.exe` (with the tune.py speed env) under a lock and waits; every model call (`llm.Ollama._req`, incl. `installed()` which raised the raw ConnectError) starts it and retries once; also started in the background at app launch.
- **One launcher**: `Workbench.bat` → `wb app` (floating mic + web UI in one process, Ollama auto-started). README rewritten as a short user guide (what to run, what to say).
- **"edit beautifully, last 10-15 sec"**: the 4B model cut 15-30 s instead of the end, then (rerun) claimed a cut and files it never made. Fixes: `make_short` (ONE call: `last_seconds` = END of the video, cut + 9:16 + transcribe + captions + title via drawtext textfile), `router.big_agents: [shorts_editor]` keeps qwen3:8b for the video editor, agent-loop FACT CHECK (workspace files named in the final answer must exist, else one nudge with the real outputs), TIME RULES + exact file names in the prompt. Real rerun: 68 s, seconds 285-300 of 300, 9:16, captions, title, truthful answer.
- Uploads: the same clip attached again (same name + size) is reused (the 1.8 GB clip had been stored 3 times). `import_file` looks in the workspace first (it could not find `clips/...`).
- `generate_image` (tools/comfy.py): ComfyUI as a connector: starts ComfyUI, picks an installed checkpoint, queues the txt2img graph (/prompt → /history → /view), saves into images/. Needs one SDXL checkpoint installed once via ComfyUI-Manager. On shorts_editor, writer, generalist, gaming_creative, linkedin_ghostwriter.
- Bug: two regexes had a literal backspace byte instead of `\b` (Start-menu shortcut ranking, the new fact check): escapes got lost when editing through a shell heredoc. Fixed; sources scanned for control characters. Lesson in CLAUDE.md: edit with the Edit tool or chr(92).
- Docs: README (user guide), ARCHITECTURE (dispatch order, services, video tools), PROJECT_REPORT (state, measurements, lagging items, next steps), SETUP, CODE_MAP regenerated.

## 0.24.0: the assistant builds its own skills; your script -> voice on a video
- **Self-built skills (`skillbook.py`)**: a short PC command with no skill yet is no longer sent to the slow, sometimes failing agent loop first. One quick model call (1.5-4 s on the 4B model, measured on the PC) writes a PLAN from fixed, fast actions (media_key, open_app/open_uri in the background, win_key, win_type, spotify_liked, wait); it runs at once, and only if every step works it is saved to data/memory/skills.json with trigger phrases in English, Roman Hinglish/Urdu, Hindi and Urdu. Next time it matches without any model (fuzzy phrase match) and runs in milliseconds. Plans are data, never code; unknown actions, non-app links (file:, cmd) and Spotify search pages are refused. A task that FAILS or gets stuck also gets a skill designed in the background (tried next time). 3 failures in a row drop a skill. Agents have `save_skill`, `list_skills`, `forget_skill`. Permissions off = no building.
  - Real-model checks: the 4B model made 'awaz full' a single 2% press and sent 'wifi settings' to the Bluetooth page, and claimed 'Arijit Singh lagao' worked by searching then pressing next. Fixed by: volume press counts in the action list, a full ms-settings table in the prompt, a built-in `settings` skill (no model), "choosing a song/artist/playlist by name -> can:false", and replies must state only what the steps do.
- Built-in skills: "next gaana lagao", "next song play karo", "skip karo", "gaana change karo", "pichla gaana lagao" now match (they did not). New: Liked Songs ("playlist like music lagao", "liked songs lagao"): opens Spotify's Liked Songs in the background and VERIFIES it plays (Spotify has no public way to start Liked Songs without its Web API); if not, the agent takes over. New: Windows settings pages ("wifi settings kholo").
- `narrate_script(video, script, output, language, voice)`: the user's own script (text or .txt) voiced word for word with the neural voice, `[0:12]` / `1:05 -` lines placed at that time, sped up max 1.35x to fit; Urdu in Urdu letters is converted to Devanagari for the Hindi voice. Real run: 12 s video, Urdu script, 7 s.
- Tests never call the real Ollama to build skills (conftest).

## 0.23.0: setup status bar, instant skills, background apps, AI video (download, dub, commentary)
- **`wb setup` said only "FAILED comfyui"**: the CLI hides child consoles (`hide_console_windows`), so pip/git output went nowhere. Every command now runs through `setup_tools.stream_run`: one live line (spinner, elapsed time, latest output), steps "1/5..5/5", and on failure the last 15 output lines plus a plain reason (disk full, no internet, file in use, wrong Python...). One crashing extra no longer hides the others; a summary prints at the end.
- ComfyUI on a slow line: PyTorch is 2.5 GB and old pip restarted a dropped download from zero. Setup now updates pip in the ComfyUI venv and uses `--resume-retries 30` (+ `--retries/--timeout`); skips PyTorch when CUDA torch already works; recreates a broken venv; refuses a half-downloaded ComfyUI folder with a clear message.
- **Instant skills (`skills.py`), no model, no GPU, ~ms**: music play/pause/next/previous, volume up/down/mute, "open <app>", time, date. English, Roman Hinglish/Urdu, Hindi (Devanagari) and Urdu script; reply in the same style. "Play music" opens Spotify in the background if needed and presses play (Spotify's window title tells paused vs playing, so "pause" never resumes). Runs first in `dispatch`; respects the Permissions panel; anything odd falls through to the model. Patterns are anchored, and "open X and do Y" / files / links are never caught.
- **Apps open in the background**: `open_app(name, background=true)` (default) launches with SW_SHOWNOACTIVATE; apps that still grab focus (Spotify, pop-ups) are minimised and focus goes back to the window you were working in (`keep_user_focus` only touches a window whose title matches the app). The computer operator is told to prefer win_* tools and media_key.
- **AI video tools** (`tools/video_ai.py`, on the shorts_editor agent, which now handles links/dubbing/commentary):
  - `video_download(url)`: yt-dlp (YouTube and ~1000 sites) into downloads/; `wb setup --video` installs it (install.bat too); auto-installs when missing outside the EXE.
  - `dub_video(input, language, output, voice, original_volume, guide)`: transcribe, rewrite each line as natural spoken target language timed to its slot (the user's direction goes in `guide`), Kokoro neural voice per line (sped up max 1.6x only if it would overrun), placed at the original timestamps, mixed over the lowered original; also writes the dubbed .srt. Languages: en, hi, ur, es, fr, it, pt, ja, zh. Urdu has no Kokoro voice: it is written in Devanagari and spoken by the Hindi voice. The writer is `models.main` when installed (the 4B model dropped sentences on the real test); Roman/Urdu-script replies are transliterated to Devanagari in one extra call (the 8B model answered in Urdu script, the 4B in Roman Urdu).
  - `overlay_picture(input, picture, ...)`: the user's photo or face-cam clip as a circle/square commentary bubble, any corner, optional time window.
  - Real run on the PC: 10.6 s English clip -> Urdu dub in 29 s (8B writer, Kokoro), photo overlay 0.7 s; YouTube download of a 19 s clip 3.7 s.
  - The agent prompt keeps the rule: no copyright-detection evasion; an overlay or dub alone does not prevent a claim, real commentary does.

## 0.22.2: review fixes (parallel tasks, job store, Windows encoding, tests on the PC)
- **Tasks that only LOOKED at the screen queued behind each other**: `look_at_screen` / `list_windows` took the desktop lock, which a runner keeps until the task ends, and every agent is told to look first. Now `LOOK_TOOLS` (read-only) take no lock; only acting tools (`SCREEN_TOOLS`) do. Looks still never run in parallel inside one task (shared `ctx.shot`).
- `active_count`/`busy` only scanned the 12 newest jobs; every quick reply is a job, so after ~12 chats a running task was "not running" (chat swapped models, triage ran behind a busy GPU). Now `_recent_live` scans every queued/running job of the last 2 days (30 for `reap`) by folder name.
- `submit` left `runner.log` open in the UI/overlay process for every task (handle leak; on Windows `prune` could not delete the folder, and still counted it as removed). Closed after Popen; prune counts only folders really gone.
- A runner that failed to start left the job "queued" forever (no pid). Now marked failed with the reason.
- Piper TTS and ffmpeg (`tools/media._run`) used the Windows codepage: Urdu/Hindi text or non-English file names crashed them. Both use UTF-8.
- `open_app`: the Start Menu lookup took the FIRST shortcut containing the name (`powershell` opened "PowerShell ISE (x86)"). `best_shortcut` prefers the exact name, skips uninstall/x86/help entries, then the shortest name.
- Tests on the user's PC: `python -m pytest -q` collected ComfyUI's tests under `data/` (98 errors) and needed `PYTHONPATH=src` → `[tool.pytest.ini_options] testpaths/pythonpath`; conftest exports `PYTHONPATH` for child processes. Windows-only test bugs fixed (file encoding, `pkill`, junctions vs `islink`, 2+ monitors, a real Ollama answering a test, a stale overlay module left by `test_imports`). Result on Windows: all tests pass.

## 0.22.0: shared data folder (automatic)
- AUTOMATIC: every start (`wb ...`, start.bat, overlay.bat, exe) links `data\\` to the shared folder once (`WB_NO_GLOBAL=1` opts out). Location = WB_HOME, else the one remembered in `%LOCALAPPDATA%\\AIWorkbench\\home.txt` (so all versions agree), else `<install drive>\\AIWorkbench\\data` (same drive: instant rename, no 5 GB copy). A lock stops overlay+UI starting together from both moving it; a failed move restores `data\\`.
- `globalize.bat` / `wb globalize [--dir]`: moves `data/` (voice models, ComfyUI, memory, chats, settings) to `%LOCALAPPDATA%\\AIWorkbench\\data` (or `WB_HOME`) and links it back with a directory junction (no admin). Run in every folder: merges, never overwrites or deletes (leftovers become `data.leftover-<time>`). install.bat does it before downloading anything.

## 0.21.2: stale install
- Running `selftest.bat` from a new unzipped folder still executed the OLD folder's code (pip editable install points at the first folder). All .bat files now set `PYTHONPATH=%~dp0src` so their own folder always wins; selftest prints which code folder it runs. Test guards the .bat files.

## 0.21.1: selftest fix
- selftest.py imported a class that does not exist (`LLM`, real name `Ollama`) so 6 checks failed on the first real run on Windows. Fixed; new tests/test_imports.py resolves every relative import in the package so this class of bug cannot ship again.

## 0.21.0: overlay and web page are ONE conversation; ChatGPT export as a maintainable memory
- **Sync bug (root cause):** chat history lived in each process's RAM (overlay vs web server = two threads) and the model choice in two places (overlay.json vs browser localStorage). Now: history comes from the shared job store (`jobs.recent_turns`), model/mode + "New chat" marker in one file `data/memory/shared_prefs.json` (`prefs.py`), `/api/prefs`, overlay polls it every second, web page applies it from `/api/state`. "New chat" button (web) / menu item (overlay). The instant-reply triage also sees the conversation now ("yes, do that" works).
- **ChatGPT import is incremental** (was: every import wiped all earlier chats, so several zips or an older+newer export lost data). Chats keyed by id + update_time; manifest `chatgpt_manifest.json` with zip hashes; same zip twice = no-op; `--prune` drops chats missing from the export; `--force` re-reads.
- Hierarchy: per-chat chunks (title, date, project id in the title) + DIGESTs per year and per project/GPT id (LLM summary of titles and first asks) stored as searchable chunks. Tools for every agent: `chatgpt_search(query, project, year)`, `chatgpt_overview`. CLI: `wb kb-status`.
- Search quality: stop-words dropped, all-words match first then any-word fallback (was: any-word only, so long questions matched noise); `source_prefix` / `since` filters.
- Library: identical file re-added is skipped (sha256), no re-summarising.
- Why these choices (web research): treat the export as source of truth and the index as rebuildable; manifest with hashes + versions; upsert not wipe; provenance per chunk; metadata filters + lexical search; LLM summaries as separate, labelled entries (never silently replacing raw text).

## 0.20.0: Knowledge library (import anything)
- New **Knowledge** tab in the web UI: "Import ChatGPT export (.zip)", add files (PDF, DOCX, TXT, MD, CSV, JSON, HTML, SRT...), a whole folder, a zip of documents, drag and drop, or paste text with a title. Also `wb add <files/folders>` and `wb library`.
- `src/workbench/library.py`: text split into ~1800-char parts in the SQLite full-text index (`library:<name>`); long documents get a local map-reduce summary (small model, max 24 sampled pieces, 3 parallel calls) stored as a searchable "SUMMARY:" entry and in data/memory/library.json. Re-adding the same name replaces it. No data leaves the PC.
- Agents get it automatically: `importers.context_for` now injects matching library parts (labelled as data), and every agent has `kb_search`, `library_list`, `library_read(name, part)` (BRAIN tools in `ToolBox.expand`).
- Endpoints: `GET /api/library`, `POST /api/library/upload?name=` (streamed), `/api/library/text`, `/api/library/delete`. `pypdf` added to the `web` extra. Scanned PDFs (no text layer) are reported, not silently dropped.

## 0.19.0: installer extras + agent docs
- `wb setup [--gpu] [--kokoro] [--comfyui] [--all]` (src/workbench/setup_tools.py): GPU speech libs, Kokoro voice + model files, ComfyUI in its own venv with ComfyUI-Manager. Idempotent, resumable downloads (.part + Range). `install.bat` runs it (ComfyUI asks y/N, ~5 GB), also installs Git. `comfyui.bat` / `wb comfyui` start it. Config section `comfyui`.
- AGENTS.md / CLAUDE.md, docs/ARCHITECTURE.md, docs/CODE_MAP.md + code-graph.json + DEPENDENCY_GRAPH.md (generated by scripts/make_graph.py), docs/PROJECT_REPORT.md.

## 0.18.0: deep review (models, races)
- Speech model loaded twice (UI preload + overlay preload raced; no lock) → `_load` lock, UI no longer preloads, single unloader thread.
- Housekeeping used the 8B model (agent factory, momentum, chat while busy) → swapped models → `cfg.default_model`. Warm-up once per model (`warm_once`).
- Voice tasks were routed twice (triage + model router) → `routed` flag skips the second LLM routing call.
- Big videos were read fully into RAM by `/files/…` → streamed with HTTP Range.

## 0.17.1
- Console hiding hid the agent browser (patched Popen added SW_HIDE) → DETACHED launches are skipped. GPU speech finds pip CUDA DLLs (`[gpu]` extra). selftest checks ffmpeg. Shorts editor no longer asks about licensing.
## 0.17.0
- Add clips: 📎 button/drag-drop (`/api/upload`, streamed to `data/workspace/clips`) and `import_file` tool (searches Downloads/Videos/Desktop/Documents/Pictures/Music + `computer.media_dirs`).
- Voice speed: STT on GPU when it validates, else CPU `small`; sentence end 0.9 s (was 1.4); overlay shows "Heard in X s on GPU/CPU". Found: 8B model was warmed at startup next to the 4B.
## 0.16.2 / 0.16.1
- "I've reviewed your complete": the `[VOICE]` hint forced 2–4 sentences → now summary first, then the full answer. Follow-ups ("view my screen") lost the original request → job context carries the last exchanges + "the real request is the earlier one". One-line stubs on review tasks get a "give the full answer" nudge.
- Agents that lacked screen tools asked for screenshots → every agent has EYES tools; asking for a screenshot/link/upload triggers a nudge to look.
## 0.16.0: speed + whole-page reading
- Speed profile (`router.prefer_small`): qwen3.5:4b for everything but hard tasks incl. vision; `jobs.parallel` 6 (autotune on the user's PC chose 8); slot poll 0.2 s.
- `win_scan` (scroll a whole window, read pages in parallel) and `browser_read_all` (loads lazy sections). Reason: LinkedIn review judged one screen and said sections were missing.
- Load test: 7 tasks in 7 processes ≈ 2 s, not 7 s (tests/test_parallel_load.py).
## 0.15.2 / 0.15.1 / 0.15.0
- Black CMD window on every task: DETACHED_PROCESS children each opened a console → CREATE_NO_WINDOW + `runtime.hide_console_windows()`.
- Conversation memory: `jobs.recent_context` feeds chat and agents ("did you type?").
- `selftest.bat` / `wb selftest`: mic, STT, TTS, web, screens, Notepad typing, background click, Spotify, browser, ffmpeg.
- Background control: `win_look/win_click/win_type/win_key/win_scroll` (PrintWindow + PostMessage). Reason: "I work on one screen, you on the other; don't take my mouse."
## 0.14.0
- STT: large-v3-turbo + Silero VAD + hallucination filter + stricter gate (`min_level`, `min_voiced_s`, `min_confidence`); TTS chain Kokoro → pyttsx3 → SAPI with data/say.log; `open_app` waits for the window and finds Start-menu apps; `media_key`.
## 0.13.1 / 0.13.0
- Overlay drag crash (`_dx` unset) fixed. Notepad "unable to type": agent asked what to type → prompt + loop nudge; UIA text setting fails on Win11 Notepad → focus + paste fallback; web_search tries several backends.
## 0.12 and earlier (summary)
- Locks/races: OS file locks (`locks.py`), atomic JSON writes, `_mutate`, job-id validation, stop wins over done. Detached per-task processes, run slots, desktop lock.
- EXE pipeline (PyInstaller onedir, `runtime.py`, `entry.py`, build_exe.bat, install.bat, SETUP.md). Agent browser (CDP, own profile, numbered elements, orange cursor, window fitting), Chrome login cloning, observer (learn reply style), permissions panel + Allow/Deny prompts, Stop all, per-screen badges, overlay menus with visible state, single polling loop in the UI.
- Perf tooling: `wb perf`, `wb autotune`, speed.bat/tune.bat; single `num_ctx`.
