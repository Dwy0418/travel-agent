@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   Travel Agent  -  Local Launch (Ollama)
echo ============================================
echo.

REM ---------- 1. Python ----------
where python >nul 2>nul
if errorlevel 1 (
  echo [X] Python not found in PATH. Install Python 3.10+ first.
  pause
  exit /b 1
)

REM ---------- 2. .env ----------
if not exist ".env" (
  if not exist ".env.example" (
    echo [X] .env.example missing. Cannot create .env.
    pause
    exit /b 1
  )
  copy ".env.example" ".env" >nul
  echo [OK] Created .env from .env.example
  echo.
  echo   ^>^> Now EDIT .env, set AMAP_KEY to your real Amap Web-Service key,
  echo      save the file, then run this file again.
  echo.
  start "" notepad ".env"
  pause
  exit /b 0
)

findstr /C:"AMAP_KEY=your_amap_web_service_key" ".env" >nul 2>nul
if not errorlevel 1 (
  echo [!] .env still has the placeholder AMAP_KEY.
  echo     Put your real Amap key in it, save, then run again.
  start "" notepad ".env"
  pause
  exit /b 0
)

REM ---------- 3. Ollama ----------
echo [..] Checking Ollama on http://localhost:11434 ...
curl -s --max-time 5 http://localhost:11434/api/version >nul 2>nul
if errorlevel 1 (
  echo [X] Ollama is not responding. Start the Ollama app first, then run again.
  pause
  exit /b 1
)
echo [OK] Ollama is running.

REM ---------- 4. Dependencies ----------
echo [..] Installing python packages (first run may take a few minutes) ...
python -m pip install -r requirements.txt --quiet --disable-pip-version-check
if errorlevel 1 (
  echo [!] pip install reported an error. If the app still starts, you can ignore it.
  echo.
)

REM ---------- 5. Launch ----------
echo [OK] Starting Streamlit at http://localhost:8501
echo      Keep this window open. Press Ctrl+C to stop.
echo.
python -m streamlit run app.py

pause
