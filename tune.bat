@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
echo Tuning Ollama for speed: parallel tasks, flash attention, 8-bit cache. Ollama will restart.
python -m workbench.cli tune
pause
