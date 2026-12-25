@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" desktop\launch_fleet_command.py
) else (
  python desktop\launch_fleet_command.py
)
