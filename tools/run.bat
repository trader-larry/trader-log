@echo off
rem Runs the REAL Trader-Log straight from this code folder, with your real
rem data, instead of the packaged TraderLog.exe.
rem
rem Use it on a PC where Windows Smart App Control blocks TraderLog.exe
rem ("could not verify its publisher"). The exe is unsigned, so Smart App Control
rem blocks every new version; Python itself is signed, so this way is allowed.
rem
rem It behaves like the installed app: same data folder (%APPDATA%\TradingJournal,
rem or your Google Drive folder if you chose one with tools\data_location.bat),
rem same .env settings, same backups, same "open on another PC" check.
rem To update: Sync (pull) in VS Code, then close this window and start it again.
rem No release zip, no Unblock, no tag needed on this PC.
rem
rem Double-click it, use the desktop shortcut (tools\make_desktop_shortcut.bat),
rem or in VS Code: Terminal > Run Task > "Run app from code (real data)".

setlocal
title Trader-Log - close this window to quit
cd /d "%~dp0.."

rem ---- 1. Find Python (same steps as tools\preview.bat) --------------------
set "PY="
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if defined PY goto have_venv

set "BASEPY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "BASEPY=py -3"
if not defined BASEPY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "BASEPY=python"
if not defined BASEPY goto no_python

echo Setting up a private Python folder (venv). This happens once...
%BASEPY% -m venv venv
if errorlevel 1 goto failed
set "PY=venv\Scripts\python.exe"

:have_venv
rem ---- 2. Install what the app needs (only when requirements.txt changes) ----
fc /b requirements.txt venv\requirements.installed >nul 2>nul
if not errorlevel 1 goto deps_ok
if not exist "venv\Scripts\python.exe" goto deps_check_only
echo Installing what the app needs. The first time takes a few minutes...
"%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt venv\requirements.installed >nul
goto deps_ok

:deps_check_only
"%PY%" -c "import flask, pandas, waitress" >nul 2>nul
if errorlevel 1 "%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:deps_ok
rem ---- 3. Start the app with the real data folder ----------------------------
rem No TRADING_JOURNAL_DATA here on purpose: it uses the same folder as the
rem installed app (or the one you chose with setx TRADING_JOURNAL_DATA).
set "TRADING_JOURNAL_DESKTOP=1"
set "UPDATE_CHECK=0"
echo.
echo Starting Trader-Log from the code folder. Your browser opens in a moment.
echo Leave this window open while you use the app. Close it to quit.
echo.
"%PY%" launcher.py
if errorlevel 1 goto failed
exit /b 0

:no_python
echo.
echo Python 3.11 or newer is not installed on this PC (or it is not on PATH).
echo   1. Go to https://www.python.org/downloads/windows/ and download Python 3.12.
echo   2. Run the installer and tick "Add python.exe to PATH" on the first screen.
echo   3. Close this window, then start it again.
pause
exit /b 1

:failed
echo.
echo Something went wrong. Take a screenshot of this window and send it to Claude.
pause
exit /b 1
