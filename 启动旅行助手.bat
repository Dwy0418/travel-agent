@echo off
setlocal
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto install
where py >nul 2>nul
if errorlevel 1 goto python
py -3.12 -m venv .venv
if not errorlevel 1 goto install
:python
python -m venv .venv
if errorlevel 1 goto fail
:install
if exist .venv\ready-v3.txt goto run
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo OK >.venv\ready-v3.txt
:run
.venv\Scripts\python.exe -B -X utf8 local_start.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Please check Python 3.12 and your network connection.
pause
exit /b 1
