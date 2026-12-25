@echo off
setlocal
cd /d "%~dp0"
python -c "import sys; sys.exit(sys.version_info[:2] != (3, 15))" >nul 2>&1
if not "%ERRORLEVEL%"=="0" goto no_python
rem Create the environment again when it is missing, moved, or its Python was updated.
.venv\Scripts\python.exe -m pip --version >nul 2>&1
if not "%ERRORLEVEL%"=="0" python -m venv --clear .venv || goto failed
set "LIST=requirements-gui.txt"
if /i "%~1"=="cli" set "LIST=requirements.txt"
if /i "%~1"=="dev" set "LIST=ai_temporary\requirements-dev.txt"
.venv\Scripts\python.exe -m pip install --disable-pip-version-check --no-cache-dir --only-binary :all: -r %LIST% || goto failed
echo Setup completed.
if "%~1"=="" pause
exit /b 0

:no_python
echo Python 3.15 is required. Install it from https://www.python.org/, add it to PATH, and run setup.bat again.
if "%~1"=="" pause
exit /b 1

:failed
echo Setup failed. Check the messages above and the internet connection, and run setup.bat again.
if "%~1"=="" pause
exit /b 1
