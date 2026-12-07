@echo off
setlocal
cd /d "%~dp0"
python ralph_feeder.py %*
