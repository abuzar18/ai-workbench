@echo off
cd /d "%~dp0data\comfyui"
venv\Scripts\python.exe main.py --listen 127.0.0.1 --port 8188
pause
