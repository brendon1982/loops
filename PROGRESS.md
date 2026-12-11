# Progress

## Goal 40: `search_file` core tool — COMPLETE

- Created `tools/search_file.py` following the `tools/read_file.py` template:
  - `TOOL_NAME`, `TOOL_SPEC`, and `search_file()` pure function.
  - Literal substring match by default; `regex=True` compiles with `re`;
    invalid regex returns `error: invalid regex: <reason>` (no exception).
  - Context windows (`context_lines`, default 5) around each match;
    overlapping/adjacent windows merge so no line prints twice.
  - `max_matches` (default 20) caps returned matches; header reports
    `matches: N of M (truncated)` when capped.
  - Directory recursion via `os.walk`, skipping `.git`, `__pycache__`,
    `node_modules` (documented `SKIP_DIRS`); binary files (NUL byte) and
    undecodable files are skipped/tolerated (`errors="replace"`).
  - Workspace-escape rejection identical to `read_file`.
  - Empty result returns `no matches for pattern: <pattern>`.
- Created `tools/test_search_file.py` with 15 tests covering all required
  behaviors. All pass: `python -m unittest tools.test_search_file` → OK.
- No other files were modified by this work (GOAL.md/PROGRESS.md/goals/*
  changes predate this iteration).