# Progress

## Goal 34: `code_outline` tool — COMPLETE

- `tools/code_outline.py` (242 lines) implements the tool on top of the
  goal-33 foundation (`tools/code`): `get_tree` cache, `language_for_path`,
  `node_range`, `node_text`, `parse_errors`. Exports `TOOL_NAME`,
  `TOOL_SPEC` (same dict shape as `tools/read_file.py`), and
  `code_outline(path, workspace, ...)`.
- Output format: one line per definition, `KIND qualified_name (start-end)`,
  kinds `class` / `method` / `function`; decorated definitions unwrapped so
  the decorator line is not double-counted; entries sorted in source order.
- Honors `codeOutlineMaxEntries` (default 50, via `max_entries` kwarg) and
  `codeToolsMaxFileSize` (default 1 MB, via `max_file_size` kwarg); files
  above the threshold are not parsed.
- Error behavior: unsupported extension message includes the supported
  list and "Use read_file for other file types"; syntax errors produce a
  warning with per-error line numbers plus the partial outline; standard
  not-found message; workspace-escape and empty-path guards.
- `tests/test_code_tools_outline.py`: 12 tests, all pass — exact entries
  and line ranges for `sample.py`, partial outline + warning for
  `broken.py`, actionable unsupported-extension error, missing file,
  empty path, path escape, file-too-large guard, entry cap, invalid cap,
  and the ~500-line performance budget (400 entries, < 50 ms).
- Not registered in any registry (per goal constraints); no existing
  files modified.
- Demo: `investigations/code-tools-demo-outline.md` outlines
  `ralphman/scheduler.py`, `tools/code/ts_adapter.py`, and
  `tests/test_code_tools_outline.py` with a quality note.
- Full suite: `python run_tests.py` — 126 modules, 1584 tests, 0 failures;
  js 18 files, 0 failed. VERDICT: PASS.