@echo off
rem Test-only stand-in for the workspace server: exits when stdin
rem (the host's redirected pipe) closes — which happens when the host
rem kills the stub — so stop/exit evidence is deterministic without
rem booting a real server. The control plane passes its derived argv
rem through; the stub ignores it.
:loop
pause >nul
goto loop