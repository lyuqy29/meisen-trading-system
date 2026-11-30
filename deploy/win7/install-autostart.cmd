@echo off
rem ============================================================
rem  install autostart for the dashboard (Windows 7 safe)
rem  uses HKCU Run key only -- no admin, no Task Scheduler,
rem  no PowerShell (Windows 7 ships PowerShell 2.0, avoid it)
rem ============================================================
setlocal
set "RUNKEY=HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
set "NAME=liuliu-trading-dashboard"
set "VBS=%~dp0run-hidden.vbs"
set "WSCRIPT=%WINDIR%\System32\wscript.exe"

if not exist "%VBS%" (
  echo [x] run-hidden.vbs not found next to this file.
  pause
  exit /b 1
)
if not exist "%~dp0start.cmd" (
  echo [x] start.cmd not found next to this file.
  pause
  exit /b 1
)

reg add "%RUNKEY%" /v "%NAME%" /t REG_SZ /d "\"%WSCRIPT%\" \"%VBS%\"" /f >nul
if errorlevel 1 (
  echo [x] failed to write the Run key.
  pause
  exit /b 1
)

echo [ok] autostart installed
echo      key:   %RUNKEY%
echo      name:  %NAME%
echo      value: "%WSCRIPT%" "%VBS%"
echo.
echo It starts hidden at your next logon (no console window).
echo Test it now without logging off:  wscript.exe "%VBS%"
echo Remove it with:                   uninstall-autostart.cmd
echo.
pause
