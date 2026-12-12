@echo off
rem Puts a "Trader-Log" shortcut on your desktop that starts the app from
rem this code folder (tools\run.bat). Run it once per PC. Running it again just
rem replaces the shortcut.

setlocal
cd /d "%~dp0.."
set "CODE=%CD%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$desk = [Environment]::GetFolderPath('Desktop');" ^
  "$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk 'Trader-Log.lnk'));" ^
  "$lnk.TargetPath = Join-Path $env:CODE 'tools\run.bat';" ^
  "$lnk.WorkingDirectory = $env:CODE;" ^
  "$lnk.IconLocation = (Join-Path $env:CODE 'static\favicon.ico') + ',0';" ^
  "$lnk.WindowStyle = 1;" ^
  "$lnk.Description = 'Trader-Log (runs from the code folder)';" ^
  "$lnk.Save();" ^
  "Write-Host ('Shortcut created: ' + (Join-Path $desk 'Trader-Log.lnk'))"
if errorlevel 1 (
    echo.
    echo Could not create the shortcut. Take a screenshot of this window and send it to Claude.
    pause
    exit /b 1
)
echo Double-click "Trader-Log" on your desktop to start the app.
