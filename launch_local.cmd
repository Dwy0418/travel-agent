@echo off
setlocal
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto run
where py >nul 2>nul
if errorlevel 1 goto python
py -3.13 -m venv .venv
if not errorlevel 1 goto run
py -3.12 -m venv .venv
if not errorlevel 1 goto run
py -3.11 -m venv .venv
if not errorlevel 1 goto run
:python
python -m venv .venv
if errorlevel 1 goto fail
:run
".venv\Scripts\python.exe" -B -X utf8 local_bootstrap.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo Local launch stopped. Read the diagnostic above; no unknown process was terminated.
pause
exit /b 1
