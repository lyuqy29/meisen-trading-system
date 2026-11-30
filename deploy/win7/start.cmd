@echo off
rem ============================================================
rem  liuliu trading dashboard -- Windows 7 launcher (portable)
rem  package layout:
rem     start.cmd          <- this file
rem     dashboard\         <- server.py / market.py / web\ ...
rem     runtime\python.exe <- Python 3.8.10 embeddable (no install)
rem  keep this file ASCII + CRLF
rem ============================================================
setlocal
cd /d "%~dp0"
if not defined PORT set "PORT=8777"

set "PY=%~dp0runtime\python.exe"
if not exist "%PY%" (
  echo [x] runtime\python.exe not found.
  echo     put the Python 3.8 portable runtime next to this file.
  echo     see README-WIN7.txt
  pause
  exit /b 1
)
if not exist "%~dp0dashboard\server.py" (
  echo [x] dashboard\server.py not found next to this file.
  pause
  exit /b 1
)

rem already serving? then exit quietly (keeps the logon task idempotent)
netstat -ano | findstr ":%PORT%" | findstr "LISTENING" >nul 2>&1
if not errorlevel 1 (
  echo [i] already running: http://127.0.0.1:%PORT%
  exit /b 0
)

rem Chinese console on zh-CN Windows 7 is GBK; :replace keeps any odd
rem character from crashing the process instead of just looking wrong.
chcp 936 >nul 2>&1
set "PYTHONIOENCODING=gbk:replace"

echo liuliu trading dashboard
echo   Python: %PY%
echo   URL:    http://127.0.0.1:%PORT%
echo   (Ctrl+C to stop)

cd /d "%~dp0dashboard"
"%PY%" -u server.py
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
