@echo off
rem ============================================================
rem  autostart entry for the Windows 7 package (invoked by run-hidden.vbs)
rem  package layout differs from the repo layout: this file sits at the
rem  package root next to dashboard\, so the log goes into dashboard\logs
rem  keep this file ASCII + CRLF
rem ============================================================
setlocal
cd /d "%~dp0"
set "LOGDIR=%~dp0dashboard\logs"
if not exist "%LOGDIR%" mkdir "%LOGDIR%" >nul 2>&1
if not exist "%LOGDIR%" mkdir "%~dp0logs" >nul 2>&1
set "LOG=%LOGDIR%\dashboard.log"
if not exist "%LOGDIR%" set "LOG=%~dp0logs\dashboard.log"

echo.>>"%LOG%"
echo [%DATE% %TIME%] --- autostart begin --->>"%LOG%"
call "%~dp0start.cmd" >>"%LOG%" 2>&1
echo [%DATE% %TIME%] --- autostart exit %ERRORLEVEL% --->>"%LOG%"
exit /b %ERRORLEVEL%
