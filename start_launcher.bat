@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
if not exist "%~dp0manager\logs" mkdir "%~dp0manager\logs"

set "PYW=%~dp0bot\.venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%~dp0bot\.venv\Scripts\python.exe"
if not exist "%PYW%" set "PYW=pythonw"

REM No console window for end users; crashes go to manager/logs/launcher.log
start "" "%PYW%" "%~dp0manager\bot_manager.py"
exit /b 0
