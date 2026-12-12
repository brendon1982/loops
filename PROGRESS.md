# PROGRESS

## Iteration: Split ralphman/tests/test_server.py — COMPLETE

- Inventoried the 711-line `ralphman/tests/test_server.py` (38 tests, 8 classes).
- Created shared helper `ralphman/tests/server_helpers.py` (sys.path bootstrap,
  `_PATH_ATTRS`, `TEST_POLL_INTERVAL`, shared imports).
- Split tests into four sibling modules, names/assertions unchanged:
  - `test_server_configure.py` (297 lines): ConfigureTest, MainArgsTest,
    FeederStartArgsTest.
  - `test_server_shutdown.py` (196 lines): SettingsEndpointTest,
    ChatStoreShutdownTest, ShutdownHandlersTest.
  - `test_server_static.py` (152 lines): IndexRenderTest,
    StaticCacheControlTest.
  - `test_server_run_tokens.py` (130 lines): ReadRunTokensTest.
- Deleted `ralphman/tests/test_server.py`.
- Verified: `python -m unittest discover -s ralphman/tests -p "test_server_*.py"`
  runs 38 tests, all OK (same count as before the split).
- Removed `ralphman/tests/test_server.py` from the ALLOWLIST in
  `tests/test_file_size_guardrail.py`; guardrail tests pass.
- All new files are under the 500-line limit.
