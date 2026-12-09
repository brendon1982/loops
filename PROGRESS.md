# Progress

## Investigation

- Error came from `ralphman/index_render.py` reading `static/index.html` relative to
  `paths.APP_DIR` (the directory of the running `server.py`).
- The failing path (`...\Temp\head_check\ralphman\static\index.html`) revealed the cause:
  a previous Ralph iteration (run 20261209-175032) created a git worktree at
  `/tmp/head_check` (= `C:\Users\Brendon Page\AppData\Local\Temp\head_check`) and started
  `python ralphman/server.py --data-dir .../smoke_head` from there as a smoke test.
- The worktree was later removed (its directory is now empty), but the server process
  (PID 27480) kept running on port 8000. Every request then 500'd because its static
  files no longer existed.
- No code bug: the repo's `ralphman/static/index.html` is intact.

## Fix

- Killed the stale smoke-test server (PID 27480).
- Restarted the real server from the workspace: `python ralphman/server.py`
  (log: `ralphman/data/server.log`).

## Verification

- `curl http://127.0.0.1:8000/` returns the rendered RalphMan index page (200).
- `/css/base.css` and `/api/goals` return 200.
- Tests: `ralphman` suite 329 tests OK; root `tests` suite 27 tests OK.