# Progress

## Goal: Split ralphman/tests/test_settings.py — COMPLETE

- Inventoried the 746-line file: 84 tests across 8 classes
  (DefaultSettingsTest, ValidateSettingsTest, SettingsStoreTest,
  BuildRalphArgsTest, ResolveReviewPipelineTest, ChannelParityTest,
  InstanceSuffixTest, SettingsPathTest). No shared fixtures beyond
  sys.path setup and a per-class setUp.
- Split into six sibling modules (test names unchanged):
  - `test_settings_defaults.py` (105 lines) — DefaultSettingsTest
  - `test_settings_validation.py` (264 lines) — ValidateSettingsTest
  - `test_settings_persistence.py` (139 lines) — SettingsStoreTest
  - `test_settings_args.py` (147 lines) — BuildRalphArgsTest +
    ResolveReviewPipelineTest
  - `test_settings_parity.py` (149 lines) — ChannelParityTest
  - `test_settings_paths.py` (64 lines) — InstanceSuffixTest +
    SettingsPathTest
- Deleted `ralphman/tests/test_settings.py`.
- Verified: `python -m unittest discover -s ralphman/tests -p
  "test_settings*.py"` runs 84 tests, all OK (same count as before).
- Removed `ralphman/tests/test_settings.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`; guardrail tests pass.
- Updated stale doc references in `ralphman/settings.py` to point at
  `test_settings_parity.py`.
- All new files are under the 500-line limit.
