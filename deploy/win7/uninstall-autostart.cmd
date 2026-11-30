@echo off
rem ============================================================
rem  remove the dashboard autostart (Windows 7 safe)
rem ============================================================
setlocal
set "RUNKEY=HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
set "NAME=liuliu-trading-dashboard"

reg query "%RUNKEY%" /v "%NAME%" >nul 2>&1
if errorlevel 1 (
  echo [i] autostart was not installed.
  pause
  exit /b 0
)

reg delete "%RUNKEY%" /v "%NAME%" /f >nul
if errorlevel 1 (
  echo [x] failed to delete the Run key.
  pause
  exit /b 1
)
echo [ok] autostart removed.
echo.
echo Note: this does not stop a dashboard that is already running.
echo To stop it, close its console window, or find and kill the process:
echo     netstat -ano ^| findstr ":8777"
echo     taskkill /F /PID ^<PID^>
echo.
pause
