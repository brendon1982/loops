@echo off
setlocal
cd /d "%~dp0"

rem Rotate the log if it exceeds ~10 MB, so repeated runs cannot
rem grow the log without bound.
set "LOG=ralphman-launch.log"
if exist "%LOG%" for %%A in ("%LOG%") do if %%~zA GTR 1048576 move /Y "%LOG%" "%LOG%.1" >nul

rem Capture the exit code: the server's own logging goes to
rem data/server.log, but fatal tracebacks and external-kill evidence
rem land here. A hard external kill leaves the launch line as the
rem last record with no exit line -- that absence is itself evidence.
echo [%date% %time%] launching server.py %*>> "%LOG%"
python server.py %* >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
echo [%date% %time%] server exited with code %RC%>> "%LOG%"
if "%RC%" NEQ "0" echo server exited with code %RC%
exit /b %RC%
