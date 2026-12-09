@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
title Building Workbench.exe
echo === Workbench EXE build ===

where python >nul 2>nul || (echo Python 3.10+ is required and was not found. Install it from python.org, tick "Add to PATH", then run this again. & pause & exit /b 1)

if not exist .buildenv\Scripts\python.exe (
  echo Creating build environment...
  python -m venv .buildenv || (echo venv failed & pause & exit /b 1)
)
call .buildenv\Scripts\activate.bat

echo Installing dependencies (first time takes a few minutes)...
python -m pip install --upgrade pip >nul
pip install -e ".[all]" pyinstaller || (echo dependency install failed & pause & exit /b 1)

echo Running tests...
pip install pytest >nul 2>nul
python -m pytest -q -x || (echo Tests failed - fix before building. & pause & exit /b 1)

echo Building...
pyinstaller --noconfirm --clean workbench.spec || (echo BUILD FAILED & pause & exit /b 1)

copy /y SETUP.md dist\Workbench\ >nul 2>nul
if not exist dist\Workbench\Workbench.exe (echo Build finished but Workbench.exe is missing & pause & exit /b 1)

echo.
echo ==============================================================
echo  DONE:  dist\Workbench\Workbench.exe
echo  - Double-click it. Needs Ollama running with your models.
echo  - Move/copy the WHOLE dist\Workbench folder anywhere you like.
echo  - If anything misbehaves, run Workbench-debug.exe to see errors.
echo ==============================================================
if /i not "%1"=="nozip" powershell -NoProfile -Command "Compress-Archive -Force -Path dist\Workbench -DestinationPath dist\Workbench.zip" && echo  Zipped: dist\Workbench.zip
pause
