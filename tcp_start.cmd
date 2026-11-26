@echo off
REM Starts the Trinity Control Panel (127.0.0.1 only) and opens your browser. Add --demo for sample data.
cd /d "%~dp0"
set PY=python
if exist ".venv\Scripts\python.exe" set PY=.venv\Scripts\python.exe
start "Trinity Control Panel" /min "%PY%" tcp\tcp_server.py %*
