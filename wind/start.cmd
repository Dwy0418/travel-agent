@echo off
setlocal
if not defined TRAVEL_AGENT_ROOT for %%I in ("%~dp0..") do set "TRAVEL_AGENT_ROOT=%%~fI"
if not exist "%TRAVEL_AGENT_ROOT%\launch_local.cmd" (
  echo Cannot find the local travel-agent source launcher. Check TRAVEL_AGENT_ROOT.
  pause
  exit /b 1
)
call "%TRAVEL_AGENT_ROOT%\launch_local.cmd" --wind %*
exit /b %errorlevel%
