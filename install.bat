@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
title Workbench installer
echo === Workbench installer (new PC setup) ===
echo.

rem 1) Python
where python >nul 2>nul
if errorlevel 1 (
  echo Python not found. Installing Python 3.12 with winget...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo Close this window, open a NEW one, and run install.bat again so Python is on PATH.
  pause & exit /b 1
)

rem 2) Ollama
where ollama >nul 2>nul
if errorlevel 1 (
  echo Ollama not found. Installing with winget...
  winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
  echo If "ollama" is still not found afterwards, close this window and run install.bat again.
)

rem 3) ffmpeg (video editing / Shorts)
where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo Installing ffmpeg...
  winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
)

rem 3b) Git (ComfyUI download)
where git >nul 2>nul
if errorlevel 1 (
  echo Installing Git...
  winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
)

rem 4) Google Chrome (the agent browser uses it)
if not exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" if not exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" if not exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" (
  echo Installing Google Chrome...
  winget install -e --id Google.Chrome --accept-package-agreements --accept-source-agreements
)

rem 5) Python packages
if not exist .venv\Scripts\python.exe python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -e ".[all]" || (echo pip install failed & pause & exit /b 1)

rem 5b) Extras: GPU speech libraries + neural voice (about 1.4 GB). ComfyUI (AI images/video, about 5 GB) only if you say yes.
echo Linking data\ to the permanent shared folder (models are downloaded once, for every version)...
python -m workbench.cli globalize
python -m workbench.cli setup --gpu --kokoro --video
set /p WANTCOMFY=Install ComfyUI for AI image/video generation (about 5 GB)? [y/N]: 
if /i "!WANTCOMFY!"=="y" python -m workbench.cli setup --comfyui

rem 6) Models (about 20 GB the first time). Edit config.yaml to use smaller ones.
echo.
echo Pulling models. This takes a while on the first run...
python -m workbench.cli pull

rem 7) Speed settings (parallel tasks, flash attention) + health check
call tune.bat
echo.
python -m workbench.cli doctor
echo.
echo ==========================================================
echo  Installed. Start with start.bat (UI) or overlay.bat (mic).
echo  First time: in the UI press "Agent browser" and sign in to LinkedIn once.
echo ==========================================================
pause
