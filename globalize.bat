@echo off
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
echo Moves data\ (voice models, ComfyUI, memory, chats) to one permanent folder and links it back.
echo Close Workbench, the overlay and ComfyUI first. Run it once in EVERY Workbench folder you have.
python -m workbench.cli globalize %*
pause
