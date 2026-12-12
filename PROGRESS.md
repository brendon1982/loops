# Progress

## Goal: Split ralphman/events_log.py — COMPLETE

`ralphman/events_log.py` (522 lines) was split into a
`ralphman/events_log/` package. Pure refactor: no behavior or API
changes; every public name is re-exported from `__init__.py`.

### Package layout

- `ralphman/events_log/__init__.py` (159 lines) — the original module
  docstring (design notes, topic taxonomy, atomicity rule) plus
  re-exports of every public name (`EventLog`, `publish`,
  `publish_transition`, `read_events`, `ack`, `get_default_log`,
  `set_default_log`, `reset_lagging_cursors`, all topic/channel/
  retention constants) via `__all__`.
- `ralphman/events_log/constants.py` (42 lines) — `RETENTION_DAYS`,
  `MAX_ROWS`, the topic constants (`GOAL_TRANSITION_TOPIC`,
  `FEATURE_TRANSITION_TOPIC`, `PIPELINE_FINISHED_TOPIC`,
  `FEATURE_REVIEWABLE_TOPIC`, `CHAT_CLASSIFY_TOPIC`), `BOARD_CHANNEL`,
  `FEATURE_CHANNEL_PREFIX`, `PRUNE_INTERVAL_SECONDS`.
- `ralphman/events_log/store.py` (357 lines) — the `EventLog` class
  (producers, consumers/cursors, retention/pruning, cursor clamping),
  the `_suppress` helper, `_default_db_path`, and the module-level
  `_lock` / `_last_prune` globals. The `tools` / `events` sys.path
  fallbacks were adjusted for the extra directory level.
- `ralphman/events_log/default.py` (59 lines) — the process-wide
  default log (`get_default_log` / `set_default_log`) and the
  module-level helpers (`publish`, `publish_transition`, `read_events`,
  `ack`, `reset_lagging_cursors`).

No module exceeds 500 lines (largest: store.py at 357).

### Import updates

None needed: every consumer imports the module by name
(`import events_log` / `from ralphman import events_log`), which
resolves to the package unchanged. The dual-import pattern
(`ralphman.events_log` vs top-level `events_log`) documented in
`ralphman/tests/consumer_shutdown_helpers.py` still works because the
package layout mirrors the old module layout.

### Guardrail

`ralphman/events_log.py` removed from `ALLOWLIST` in
`tests/test_file_size_guardrail.py` (the allowlist is now empty).

### Verification

- `python -m unittest ralphman.tests.test_events_log` — 13 tests OK.
- `python -m unittest ralphman.tests.test_module_split
  ralphman.tests.test_consumer_shutdown_dispatcher
  ralphman.tests.test_consumer_shutdown_paths
  ralphman.tests.test_consumer_shutdown_pipeline` — 22 tests OK.
- `python -m unittest tests.test_file_size_guardrail` — OK.
- Full suite (`python run_tests.py`): 1556 tests, 1 failure —
  `tools/test_tools_helpers` ("NO TESTS RAN"), which fails
  identically on the clean tree (verified via `git stash`); it is
  pre-existing and unrelated to this refactor.
