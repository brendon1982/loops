# Progress — Goal 72: shell grammar dependencies

## Done
- Added `tree-sitter-bash==0.25.1` and `tree-sitter-powershell==0.26.4` to `requirements.txt` (kept `tree-sitter-go==0.25.0`).
- `pip install -r requirements.txt` succeeded; all six tree-sitter packages import cleanly (verified via `python -c "import ..."`).
- Updated README dependency section to list all five grammar packages.
- Full test suite: `python run_tests.py` → VERDICT: PASS (140 python modules / 1838 tests, 18 JS files, 0 failures).

Goal complete.