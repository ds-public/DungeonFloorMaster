@echo off
setlocal
set "PYTHONPATH=%~dp0."
rem pythonw.exe shows no error, so check the environment first.
"%~dp0.venv\Scripts\python.exe" -c "import PySide6" >nul 2>&1
if not "%ERRORLEVEL%"=="0" goto not_ready
start "" "%~dp0.venv\Scripts\pythonw.exe" -m dungeon_floor_master.gui %*
exit /b 0

:not_ready
echo Run setup.bat first.
pause
exit /b 1
