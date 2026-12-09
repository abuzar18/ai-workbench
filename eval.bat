@echo off
rem Self-evaluation: runs the real test tasks in evals\tasks.yaml and scores them (compare with the last run).
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
if exist ".venv\Scripts\activate.bat" call ".venv\Scripts\activate.bat"
python -m workbench.cli eval %*
pause
