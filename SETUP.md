# Workbench: setup on a new PC (Windows 10/11)

Workbench is an AI assistant: voice + text, web search, PC/browser control, video editing, stories, writing in your voice.
By default everything runs on your PC through Ollama. Optional: a cloud brain (see "Cloud brain" below); tools still run here.

## What the PC needs
| | Minimum | Good |
|---|---|---|
| GPU | NVIDIA 8 GB VRAM (RTX 3060/3070) | 12 GB+ |
| RAM | 16 GB | 32 GB |
| Disk | 30 GB free (models ~20 GB) | SSD |
| OS | Windows 10/11 | |
| Software | Python 3.10+, Ollama, Google Chrome, ffmpeg | `install.bat` installs all of it |

## Install (2 steps)
1. Unzip anywhere (for example `C:\Workbench`). Avoid folders that need admin rights.
2. Double-click **`start.bat`** (every day, also the first time). It installs Python / Ollama / ffmpeg via winget if missing, the
   Python libraries, the models (`wb ready`), the browser engine, then starts the floating mic + web UI in one process. At the end
   it lists the **optional parts** and the command for each missing one:
   - `wb setup --comfyui` images/video engine (~5 GB) · `wb setup --wan` real motion for stories (18 GB) · `wb setup --kokoro` neural voice
   - `install.bat` = the same extras in one go (GPU speech libraries, neural voice, ComfyUI); `tune.bat` = speed settings for Ollama.

## Cloud brain (optional)
Connect tab in the web page (or say "gemini laga do, key ..."): pick Gemini / OpenAI / Groq / OpenRouter / Hugging Face / your own
server, paste the key, model = auto. What each provider adds: Gemini = whole-video understanding, speech-to-text, live Google search,
images and real motion (images/motion need its paid tier); OpenAI = speech-to-text (Whisper) and images; Groq = very fast chat +
Whisper speech-to-text; all of them = chat, tools, vision and video understanding from frame sheets. Anything a provider cannot do
runs locally. With a cloud brain for every task: 12 tasks at once, and `wb ready` downloads only the small offline model.

Prefer one file? Run **`build_exe.bat`** once on any PC with Python: it produces `dist\Workbench\Workbench.exe`.
Copy that whole folder to other PCs; they only need Ollama + the models.

## First-time setup inside the app (2 minutes)
1. **Share screens**: tick which screens the assistant may see (screen buttons in the UI or the 🖥 menu on the floating mic).
2. **Agent browser**: press **Agent browser** (or `python -m workbench.cli browser`). A separate Chrome window opens;
   sign in to LinkedIn / Upwork / Gmail there **once**. The login is kept in `data\browser_profile`.
2b. **Use my Chrome logins** (Permissions tab, or `python -m workbench.cli clone-profile`): copies your sign-ins into the agent browser once so it is
   already logged in to LinkedIn/Upwork/Gmail. Chrome must be closed during the copy (it offers to close it). Repeat if a site logs the agent out.
3. Optional: **Learn from my screen** (see below).
4. Say or type a task. Say "Chat" mode for plain fast conversation.

## Working while it works (the "second screen" setup)
- Website tasks run in the **agent browser**: a separate window driven through Chrome's DevTools protocol. It does **not** use your
  mouse or keyboard, so keep working on screen 1 while it works on screen 2. A small orange "Workbench" dot shows where it clicks.
- It opens on the highest-numbered screen you shared. To choose: `browser_screen: 2` in `config.yaml`.
- Several tasks run at once (`jobs.parallel: 6` locally, `jobs.cloud_parallel: 12` with a cloud brain); `tune.bat` makes Ollama serve them together.
- Desktop programs (editor, Explorer...) are controlled through Windows UI Automation and need no cursor in most cases;
  pixel clicks fall back to the real mouse for a split second and put the cursor back.
- Tasks that must use the real mouse take turns automatically (one at a time) so they never fight.

## Learn from my screen
Turn on **Learn from my [screen N]** in the UI or 🖥 menu. Every ~45 seconds, if the screen changed and no task is running, a vision
model reads it. If it is a chat or comment thread, it saves *their message → your reply* as **text**; the screenshot is deleted at once.
Those examples are added to the writing style so drafts sound like you and answer like you would. It skips incognito / password / bank
windows. `python -m workbench.cli observe forget` (or the Forget button) deletes everything it learned.

## Moving to another PC
Copy the folder, run `start.bat`. To keep what the assistant learned (chats, skills, cloud key), also copy `data\memory` and `agents\`.
To hand over a **clean** copy (no chats, memory or logins): `python scripts\package_release.py` -> `workbench-release.zip`.

## Models and speed
`config.yaml` > `models`. 8 GB GPU: keep `main: qwen3:8b` (or `qwen3-vl:8b` to avoid model swapping), `chat: qwen3.5:4b`.
If tasks feel slow or crash with out-of-memory: set `jobs.parallel: 2` and run `tune.bat` again.

## Permissions and stopping
- Permissions tab (web UI) or the 🖥 menu on the floating mic: which screens are visible (each screen also shows a 👁 visible / ⛔ private / 🤖 working badge),
  camera, mouse & keyboard, agent browser, self-built tools, and **Ask me before sending / posting**.
- If a task needs something not allowed yet, it **pauses and asks**: Allow / Deny on the mic, in the UI, or say "yes" / "no".
- **⏹** on the mic or **Stop all** in the UI stops every task and the voice immediately.

## Speed
Run `speed.bat` once per PC: it measures how many tasks your GPU really runs at once and saves the best. `python -m workbench.cli perf` shows where time goes.

## Troubleshooting
- `python -m workbench.cli doctor` lists what is missing.
- Mic not working: Windows Settings > Privacy > Microphone; pick the right default input device.
- "Agent browser did not start": install Chrome, or set the `WB_BROWSER_EXE` environment variable to a browser path.
- Windows shows the agent window on the wrong screen the first time: drag it where you want once; Chrome remembers.
- EXE misbehaves: run `Workbench-debug.exe` (shows a console); crashes are written to `data\crash.log`.

## If you sell or share it
- Use `scripts\package_release.py` so none of your data leaves with it.
- Tell buyers it controls the PC, browser and (optionally) camera, and that screen learning is opt-in. Keep that consent
  visible in your listing; platforms and some countries require it for screen-capturing software.
- Models are downloaded by the buyer from Ollama under their own licenses (check each model's license before bundling any weights).

---
## हिंदी में छोटा सार
1. ज़िप खोलो → `install.bat` चलाओ (सब कुछ खुद इंस्टॉल करेगा) → रोज़ सिर्फ़ `Workbench.bat` (Ollama और ComfyUI वो ख़ुद चलाता है)।
2. UI में **Agent browser** दबाओ, उस नई Chrome विंडो में LinkedIn वगैरह में **एक बार** लॉगिन करो।
3. अब वेबसाइट वाले काम उसी अलग विंडो में चलेंगे। तुम्हारा माउस/कीबोर्ड इस्तेमाल नहीं होता, तुम दूसरी स्क्रीन पर अपना काम करते रहो।
4. **Learn from my screen** चालू करो तो वो तुम्हारे जवाब सीखता रहेगा (स्क्रीनशॉट तुरंत डिलीट, सिर्फ़ टेक्स्ट सेव)।
5. दूसरे PC पर ले जाना हो तो फोल्डर कॉपी करो और `install.bat` चलाओ; दूसरों को देना/बेचना हो तो `scripts\package_release.py` से साफ़ ज़िप बनाओ।

## Self test
Double-click selftest.bat (or `wb selftest`). It checks mic, speech, TTS, Notepad typing, background clicks, Spotify, browser and Ollama on your PC and writes data/selftest.txt. Send that file when something fails.

## Optional extras (one command)
`python -m workbench.cli setup --all` (or answer the questions in `install.bat`) installs: GPU speech libraries (~1 GB), the Kokoro neural voice (~350 MB),
and ComfyUI for AI image/video (~5 GB, its own folder `data\comfyui` and virtual environment, with ComfyUI-Manager). Pick parts with `--gpu`, `--kokoro`, `--video` (yt-dlp downloads), `--comfyui`. A live status line shows progress; a failure prints the reason.
You do not need to start ComfyUI for tasks (the assistant starts it). Open `comfyui.bat` only to install models: models for it (Wan 2.1, LTX-Video, SDXL...) are downloaded from inside ComfyUI via the Manager.
For developers/AI agents: read `AGENTS.md`, then `docs/CODE_MAP.md`. Project history: `docs/PROJECT_REPORT.md`, `docs/CHANGELOG.md`.
