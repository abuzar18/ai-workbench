@echo off
rem ============================================================================================
rem  WORKBENCH - the ONLY file you need. Double-click it every day.
rem  First run on a new PC: it installs whatever is missing (Python libraries, Ollama, ffmpeg,
rem  the AI models, the browser engine). Later runs: it checks in a few seconds and starts.
rem  Then: floating mic + web page (one process). Close the mic pill to quit.
rem
rem  At the end of the checks it prints "Optional parts" (cloud brain, ComfyUI, real motion,
rem  image model, neural voice) with the command for anything missing. Shortcuts:
rem    start.bat wan      download Wan 2.2 (18 GB) = story shots with REAL motion, then start
rem    start.bat extras   GPU speech libraries + neural voice + ComfyUI, then start
rem    start.bat check    only check / install, do not start the app
rem  Cloud brain (Gemini, OpenAI, Groq, OpenRouter, Hugging Face, your own server):
rem    web page > Connect tab, or say "gemini laga do, key ...". Optional; local works without it.
rem ============================================================================================
setlocal
cd /d "%~dp0"
title Workbench
chcp 65001 >nul
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "MODE=%~1"
echo.
echo  ==== Workbench: checking everything ====

rem [1/5] Python 3.10+
where python >nul 2>nul
if errorlevel 1 (
  echo  [1/5] Python is missing - installing Python 3.12 ...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo  Python installed. CLOSE this window and double-click start.bat again.
  pause
  exit /b 1
)
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo  [1/5] Python is too old - Workbench needs 3.10 or newer. Installing Python 3.12 ...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo  CLOSE this window and double-click start.bat again.
  pause
  exit /b 1
)
echo  [1/5] Python OK

rem [2/5] Python libraries (only installs when something is missing)
python -c "import workbench, httpx, yaml, pydantic, numpy, faster_whisper, sounddevice, ddgs, trafilatura, cv2, playwright" >nul 2>nul
if errorlevel 1 (
  echo  [2/5] Installing the Python libraries - a few minutes, one time ...
  python -m pip install --disable-pip-version-check -e ".[all]"
  if errorlevel 1 (
    echo  Full install failed, trying the core libraries only ...
    python -m pip install --disable-pip-version-check -e .
  )
)
echo  [2/5] Libraries OK

rem [3/5] Programs: Ollama (local AI models) and ffmpeg (video)
where ollama >nul 2>nul
if errorlevel 1 if not exist "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe" (
  echo  [3/5] Installing Ollama ...
  winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo  [3/5] Installing ffmpeg ...
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
  echo  If ffmpeg is still "not found" below, close this window and start again.
)
echo  [3/5] Programs OK

rem Optional extras on request (start.bat wan / start.bat extras)
if /i "%MODE%"=="wan" (
  echo  Downloading Wan 2.2 for real motion (18 GB, continues after a dropped connection^) ...
  python -m workbench.cli setup --comfyui --wan
)
if /i "%MODE%"=="extras" (
  echo  Installing extras: GPU speech libraries, neural voice, ComfyUI ...
  python -m workbench.cli setup --all
)

rem [4/5] Start Ollama, download missing models, browser engine, list optional parts
echo  [4/5] Models and helpers ...
python -m workbench.cli ready
if errorlevel 1 (
  echo  Something above needs attention. The app starts anyway.
)
if /i "%MODE%"=="check" (
  echo  Checks done (start.bat check^). Double-click start.bat to start the app.
  pause
  exit /b 0
)

rem [5/5] Start: floating mic + web page
echo  [5/5] Starting Workbench (mic + web page). Close the mic pill to quit.
python -m workbench.cli app
if errorlevel 1 pause
