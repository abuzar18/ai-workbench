@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
echo Measuring 1-4 parallel tasks on your GPU (restarts Ollama a few times, about 5 minutes). Close games/video apps first.
python -m workbench.cli autotune
echo.
python -m workbench.cli perf
pause
