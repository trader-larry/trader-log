@echo off
rem Where your Trader-Log data lives: this PC, or Google Drive (for using
rem it from more than one PC). See docs\USER_GUIDE.md, "Use it on more than one PC".
rem
rem Double-click this file and pick from the menu, or in VS Code:
rem   Terminal > Run Task > "Data: use Google Drive"
rem   Terminal > Run Task > "Data: move back to this PC (undo)"
rem   Terminal > Run Task > "Data: where is my data?"
rem
rem   tools\data_location.bat drive    move data to / connect this PC to Google Drive
rem   tools\data_location.bat local    move data back to this PC (undo)
rem   tools\data_location.bat status   show where the data is

setlocal
cd /d "%~dp0.."

rem Any Python 3 works (only built-in parts are used).
set "PY="
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY py -3 -c "" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "" >nul 2>nul && set "PY=python"
if not defined PY goto no_python

set "MODE=%~1"
if /i "%MODE%"=="drive" goto drive
if /i "%MODE%"=="local" goto local
if /i "%MODE%"=="status" goto status
echo.
echo   1 = Use Google Drive (move my data there, or connect this PC to it)
echo   2 = Move my data back to this PC (undo)
echo   3 = Just show me where my data is
choice /c 123 /n /m "Type 1, 2 or 3: "
if errorlevel 3 goto status
if errorlevel 2 goto local
goto drive

:drive
%PY% tools\data_location.py to-drive
goto done
:local
%PY% tools\data_location.py to-local
goto done
:status
%PY% tools\data_location.py status
goto done

:done
echo.
pause
exit /b 0

:no_python
echo.
echo Python is not installed on this PC (or it is not on PATH).
echo Install Python 3.12 from https://www.python.org/downloads/windows/
echo and tick "Add python.exe to PATH" on the first screen, then try again.
pause
exit /b 1
