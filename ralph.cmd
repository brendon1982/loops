@echo off
setlocal
cd /d "%~dp0"
python -c "import tree_sitter" 2>nul || (echo Tree-sitter is required. Run: pip install -r requirements.txt & exit /b 1)
python -u -m ralph %*
