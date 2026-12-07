@echo off
setlocal
cd /d "%~dp0"
python ralph.py --max-iterations 100 --max-steps 250 %*
