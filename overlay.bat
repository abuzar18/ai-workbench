@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
python -c "import workbench, httpx, yaml, pydantic, faster_whisper, sounddevice" >nul 2>&1
if errorlevel 1 (
  echo First run: installing libraries. This takes a few minutes...
  python -m pip install -e ".[all]"
)
echo Starting the floating mic. It stays on top of every window. Close it with the X on the pill.
python -m workbench.cli overlay
pause
