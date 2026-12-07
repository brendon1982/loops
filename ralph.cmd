@echo off
setlocal
cd /d "%~dp0"
python -u -m ralph %*
