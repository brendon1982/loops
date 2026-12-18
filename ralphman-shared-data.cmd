@echo off
setlocal
cd /d "%~dp0"

rem Bridge launcher: runs the server against the SHARED source data
rem folder (ralphman/data) regardless of whether the code runs from
rem the source checkout or from the dist/ artifact. This is the
rem "awkward phase" convenience: rebuilds wipe dist/ - including any
rem data copied into it - so keeping the live data under the source
rem tree means a rebuild never destroys accumulated board/chat state.
rem
rem When full source/data separation lands (data outside the code
rem tree, e.g. %APPDATA%), this launcher is replaced by pointing the
rem server at that location via --data-dir.
rem
rem House style mirrors ralphman/ralphman.cmd: ~10 MB log rotation,
rem launch/exit evidence lines with a pre-launch crash marker, and
rem BOM-less UTF-8 console+log piping (no Tee-Object/Out-File
rem UTF-16/BOM corruption on PS 5.1).
set "LOG=ralphman-launch.log"
if exist "%LOG%" for %%A in ("%LOG%") do if %%~zA GTR 1048576 move /Y "%LOG%" "%LOG%.1" >nul

rem The shared data folder lives under the source checkout.
set "DATA_DIR=%~dp0ralphman\data"
rem The source checkout root is this launcher's own directory. When the
rem server runs from the dist artifact, paths.ROOT_DIR would otherwise
rem resolve to the dist/ folder (the parent of dist/ralphman), so loops
rem would edit the throwaway build copy. Passing --root points ROOT_DIR
rem back at the real source checkout, which is where loops must work.
rem %~dp0 always ends with a backslash, and "C:\path\" expands to a
rem quote-escaped token in cmd that glues every following argument into
rem one string (this silently swallowed --data-dir/--port into --root).
rem Trim the trailing backslash with a substring; later uses build the
rem path with an explicit backslash, so no trailing-backslash var exists.
set "SOURCE_ROOT=%~dp0"
set "SOURCE_ROOT=%SOURCE_ROOT:~0,-1%"
if not exist "%DATA_DIR%" (
    echo ERROR: shared data folder not found at "%DATA_DIR%".
    echo        This launcher expects the source checkout's data folder.
    exit /b 1
)

rem Resolve the server entry point: prefer the dist artifact when it
rem exists - that is the point of this launcher - otherwise fall back
rem to the source checkout. Arguments pass through.
rem NOTE: no parentheses inside rem lines within if-blocks below;
rem cmd mis-parses them and executes comment fragments as commands.
set "SERVER=%~dp0dist\ralphman\server.py"
set "VENV_ACT=%~dp0dist\.venv\Scripts\activate.bat"
if not exist "%SERVER%" (
    set "SERVER=%~dp0ralphman\server.py"
    set "VENV_ACT="
)

rem When running the dist artifact, set up its import roots and venv
rem exactly as the generated dist/ralphman.cmd does; the data dir
rem still points at the shared source folder above.
if defined VENV_ACT (
    set "PYTHONPATH=%~dp0dist\ralphman;%~dp0dist;%~dp0dist\shared;%~dp0dist\tools"
    call "%VENV_ACT%"
)

echo [%date% %time%] launching %SERVER% --root "%SOURCE_ROOT%" --data-dir "%DATA_DIR%" %* >> "%LOG%"
echo [%date% %time%] server starting (crash marker)>> "%LOG%"
python "%SERVER%" --root "%SOURCE_ROOT%" --data-dir "%DATA_DIR%" %* 2>&1 | powershell -NoProfile -Command "$e=New-Object Text.UTF8Encoding($false); while($null -ne ($l=[Console]::In.ReadLine())){ [Console]::Out.WriteLine($l); [Console]::Out.Flush(); [IO.File]::AppendAllText('%LOG%',$l+[Environment]::NewLine,$e) }"
set "RC=%ERRORLEVEL%"
echo [%date% %time%] server exited with code %RC% >> "%LOG%"
if "%RC%" NEQ "0" echo server exited with code %RC%
exit /b %RC%
