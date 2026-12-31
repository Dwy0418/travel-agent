@echo off
setlocal
if not defined TRAVEL_AGENT_ROOT for %%I in ("%~dp0..") do set "TRAVEL_AGENT_ROOT=%%~fI"
"%TRAVEL_AGENT_ROOT%\.venv\Scripts\python.exe" -B "%~dp0wind.py" --open
if errorlevel 1 pause
