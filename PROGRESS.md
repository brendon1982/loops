# Progress

## Goal: Split ralphman/settings.py (596 lines) — COMPLETE

### Done
- Split `ralphman/settings.py` into a `ralphman/settings/` package:
  - `defaults.py` (286 lines): `DEFAULTS`, `DATA_DIR`, `SETTINGS_FILE`,
    `instance_suffix`, `settings_path`, `LOOP_PROMPT_MAX`,
    `LEGACY_LOOP_PROMPT`, `default_settings`.
  - `validation.py` (242 lines): `validate_settings`,
    `validate_review_pipeline`, `resolve_review_pipeline`.
  - `store.py` (68 lines): `SettingsStore`.
  - `args.py` (43 lines): `build_ralph_args`.
  - `__init__.py` (49 lines): re-exports the full public API with
    `__all__`; no import-site changes needed anywhere in the repo.
- Removed `"ralphman/settings.py"` from ALLOWLIST in
  `tests/test_file_size_guardrail.py` (guardrail passes; all package
  files are < 500 lines).

### Verification
- `python -m unittest` on all six settings test modules: 84 tests OK.
- `test_ralph_feeder`, `shared/tests/test_prompt_files`,
  `ralphman/tests/test_board_seed`: OK.
- Full suite (`run_tests.py`): 1556 tests, only pre-existing failure is
  `tools/test_tools_helpers` ("NO TESTS RAN"), which fails identically on
  the unmodified HEAD (verified via `git stash`).

### Notes
- `tools/test_tools_helpers` "NO TESTS RAN" is a pre-existing condition
  unrelated to this goal (reproducible on clean HEAD).