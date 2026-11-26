@echo off
REM Task Scheduler wrapper for auto-store. Does nothing unless neutral.auto_store is true AND live trading is on in config.json.
cd /d "%~dp0"
if not exist logs mkdir logs
".venv\Scripts\python.exe" neutral.py --auto >> logs\neutral-auto.log 2>&1
