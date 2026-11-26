@echo off
REM Starts the Neutral panel (127.0.0.1:8766 only) and opens your browser. Add --demo for sample data.
cd /d "%~dp0"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
start "Trinity Neutral Reserve" /min "%PY%" neutral.py --panel %*
