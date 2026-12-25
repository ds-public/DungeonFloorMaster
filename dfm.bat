@echo off
setlocal
set "PYTHONPATH=%~dp0."
if not exist "%~dp0.venv\Scripts\python.exe" goto not_ready
"%~dp0.venv\Scripts\python.exe" -m dungeon_floor_master %*
exit /b %ERRORLEVEL%

:not_ready
echo Run setup.bat first. 1>&2
exit /b 1
