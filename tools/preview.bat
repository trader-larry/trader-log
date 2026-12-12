@echo off
rem Runs Trader-Log straight from this code folder, so you can see your
rem edits BEFORE you tag a release. The installed app and your real data are never
rem touched: the preview uses its own data folder, its own port (5056), and never
rem makes backups or checks for updates.
rem
rem Double-click this file, or from the VS Code terminal (cmd):  tools\preview.bat
rem   tools\preview.bat demo   - made-up demo trades (log in as Demo Trader / demo)
rem   tools\preview.bat real   - a fresh COPY of your real data (log in as usual)
rem
rem Template (.html) edits show when you refresh the browser.
rem Python (.py) edits need a restart: close the window and run this again.

setlocal
title Trader-Log PREVIEW
cd /d "%~dp0.."

rem ---- 1. Find Python ------------------------------------------------------
set "PY="
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if defined PY goto have_venv

set "BASEPY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "BASEPY=py -3"
if not defined BASEPY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "BASEPY=python"
if not defined BASEPY goto no_python

echo Setting up a private Python folder (venv) for the preview. This happens once...
%BASEPY% -m venv venv
if errorlevel 1 goto failed
set "PY=venv\Scripts\python.exe"

:have_venv
rem ---- 2. Install what the app needs (again only when requirements.txt changes)
fc /b requirements.txt venv\requirements.installed >nul 2>nul
if not errorlevel 1 goto deps_ok
if not exist "venv\Scripts\python.exe" goto deps_check_only
echo Installing what the app needs. The first time takes a few minutes...
"%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
copy /y requirements.txt venv\requirements.installed >nul
goto deps_ok

:deps_check_only
rem Using a .venv folder: just make sure the basics are there.
"%PY%" -c "import flask, pandas, waitress" >nul 2>nul
if errorlevel 1 "%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:deps_ok
rem ---- 3. Pick the data --------------------------------------------------------
set "MODE=%~1"
if /i "%MODE%"=="demo" goto demo
if /i "%MODE%"=="real" goto real
echo.
echo Which data should the preview use?
echo   1 = Demo trades (made up)
echo   2 = A fresh copy of my real data (the real database is not changed)
choice /c 12 /n /m "Type 1 or 2: "
if errorlevel 2 goto real
goto demo

:demo
set "TRADING_JOURNAL_DATA=%USERPROFILE%\TradingJournal-demo"
if not exist "%TRADING_JOURNAL_DATA%\trading_journal.db" (
    echo Making demo trades. This takes about 10 seconds...
    "%PY%" tools\make_demo_data.py
    if errorlevel 1 goto failed
)
echo.
echo Log in as:  Demo Trader   password:  demo
goto run

:real
set "TRADING_JOURNAL_DATA=%USERPROFILE%\TradingJournal-preview"
"%PY%" tools\preview_copy.py "%TRADING_JOURNAL_DATA%"
if errorlevel 1 goto failed
echo.
echo Log in with your usual username and password.
echo Anything you change in the preview only changes the copy.
goto run

:run
set "TRADING_JOURNAL_DESKTOP=1"
set "TRADING_JOURNAL_PREVIEW=1"
set "TRADING_JOURNAL_PORT=5056"
set "BACKUP=0"
set "UPDATE_CHECK=0"
echo.
"%PY%" launcher.py
if errorlevel 1 goto failed
exit /b 0

:no_python
echo.
echo Python 3.11 or newer is not installed on this PC (or it is not on PATH).
echo   1. Go to https://www.python.org/downloads/windows/ and download Python 3.12.
echo   2. Run the installer and tick "Add python.exe to PATH" on the first screen.
echo   3. Close VS Code / this window, then run tools\preview.bat again.
pause
exit /b 1

:failed
echo.
echo Something went wrong. Take a screenshot of this window and send it to Claude.
pause
exit /b 1
