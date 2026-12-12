@echo off
rem Opens a DEMO copy of Trader-Log full of made-up trades, for screenshots.
rem Your real data is never touched: the demo has its own folder and its own port.
rem Double-click this file. Log in as "Demo Trader" with password "demo".
rem To get a brand new set of demo trades, run this file with the word fresh:  demo.bat fresh

setlocal
title Trader-Log DEMO - close this window to quit
cd /d "%~dp0.."

set "TRADING_JOURNAL_DESKTOP=1"
set "TRADING_JOURNAL_DATA=%USERPROFILE%\TradingJournal-demo"
set "TRADING_JOURNAL_PORT=5055"
set "BACKUP=0"
set "UPDATE_CHECK=0"

set "PY="
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY set "PY=python"

"%PY%" -c "import flask, pandas, waitress" >nul 2>nul
if errorlevel 1 (
    echo Installing what the app needs. This only happens once...
    "%PY%" -m pip install -r requirements.txt
)

if /i "%~1"=="fresh" (
    "%PY%" tools\make_demo_data.py --fresh
    if errorlevel 1 goto failed
) else if not exist "%TRADING_JOURNAL_DATA%\trading_journal.db" (
    echo Making demo trades. This takes about 10 seconds...
    "%PY%" tools\make_demo_data.py
    if errorlevel 1 goto failed
)

echo.
echo Log in as:  Demo Trader   password:  demo
echo.
"%PY%" launcher.py
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo Something went wrong. Take a screenshot of this window and send it to Claude.
pause
