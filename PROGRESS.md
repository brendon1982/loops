# Progress

## Goal: Prompt-file injection helper (shared/prompt_files.py) — COMPLETE

### Done
- **`shared/prompt_files.py`** (new): `guidance_sections(workspace, prompt_files, per_file_cap=8000)`
  returns `[(header, content), ...]` for existing, readable files.
  - Header = the path as given; missing/unreadable files skipped silently.
  - Rejects absolute paths (POSIX/Windows/drive-letter/UNC) and any path
    with a `..` component.
  - Truncation mirrors `read_text()` in `ralphman/loop/context.py`
    (read cap+1, cut at cap, append `"\n\n... [truncated]"`).
  - Order of `prompt_files` preserved.
- **`ralphman/settings.py`**: added `promptFiles` (default `["AGENTS.md"]`),
  `promptFileLimit` (default 8000, min 1000, in `_INT_FIELDS`), and
  `projectGuidanceHint` (default preamble string) to DEFAULTS +
  `validate_settings` (list-of-strings validation, absolute/`..` rejection,
  stripping, range check).
- **`ralphman/loop/settings.py`**: added `prompt_files`, `prompt_file_limit`,
  `project_guidance_hint` fields to the engine `Settings` dataclass
  (defaults in `__post_init__` for the list).
- **Mapping paths**: `ralphman/scheduler_service.py::_build_loop_settings`
  and `ralphman/coordinator/defaults.py::_build_loop_settings` now pass the
  three new keys through.
- **UI**: `ralphman/static/partials/view-settings.html` (three new inputs in
  the "Loop progress record" section) and `ralphman/static/js/settings.js`
  (el map, MODIFIED_FIELD_SPECS, render, collect, client validation).
- **Tests**:
  - `shared/tests/test_prompt_files.py` (new, 17 tests): skip missing,
    reject traversal/absolute, truncation marker, order preserved, default
    cap, settings defaults/validation/roundtrip for the three keys.
  - `ralphman/tests/test_settings.py`: added the three new engine fields to
    `ChannelParityTest.EXEMPT` (no CLI counterpart, `progress_limit`
    precedent).
  - `ralphman/tests/settings.test.js`: fixture + el map extended with the
    three new keys.

### Verified
- `python -m unittest shared.tests.test_prompt_files` — 17 OK
- `python -m unittest ralphman.tests.test_settings` — 84 OK
- `node ralphman/tests/settings.test.js` — 67 passed, 0 failed
- `python -m unittest discover -s shared/tests -t .` — 65 OK
- `ralphman.tests.test_scheduler_service`, `test_module_split`,
  `test_coordinator_api`, `test_coordinator_scheduling` — OK
- Manual: both `_build_loop_settings` paths produce the new fields.

### Notes for goal 12 (wiring)
- No prompt wiring yet, per constraint. Inject the `projectGuidanceHint`
  preamble above the sections returned by `guidance_sections()`.