@echo off
setlocal
cd /d "%~dp0"

rem Rotate the log if it exceeds ~10 MB, so repeated runs cannot
rem grow the log without bound.
set "LOG=ralphman-launch.log"
if exist "%LOG%" for %%A in ("%LOG%") do if %%~zA GTR 1048576 move /Y "%LOG%" "%LOG%.1" >nul

rem Output goes to the console AND the log: the server is piped through a
rem PowerShell one-liner that reads each line, echoes it to the console
rem (flushed, so output stays live), and appends it to the log as BOM-less
rem UTF-8, avoiding Tee-Object/Out-File UTF-16/BOM corruption on PS 5.1.
rem server.py also writes its own richer log to data/server.log.
rem Evidence taxonomy (read the LAST lines of this log):
rem   - launch line, then exit line            -> clean exit; RC tells crash vs stop
rem   - launch line + shutdown line, no exit   -> server stopped gracefully but this
rem                                               wrapper was killed before it could
rem                                               record the code (tree kill)
rem   - launch line only, no shutdown/exit     -> hard external kill of the tree
rem The crash marker below is written before launch: if it is the last
rem line after a death, even the launch echo never completed.
echo [%date% %time%] launching server.py %*>> "%LOG%"
echo [%date% %time%] server starting (crash marker)>> "%LOG%"
python server.py %* 2>&1 | powershell -NoProfile -Command "$e=New-Object Text.UTF8Encoding($false); while($null -ne ($l=[Console]::In.ReadLine())){ [Console]::Out.WriteLine($l); [Console]::Out.Flush(); [IO.File]::AppendAllText('%LOG%',$l+[Environment]::NewLine,$e) }"
set "RC=%ERRORLEVEL%"
echo [%date% %time%] server exited with code %RC%>> "%LOG%"
if "%RC%" NEQ "0" echo server exited with code %RC%
exit /b %RC%
