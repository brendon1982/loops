# Progress

## Goal: Split ralphman/migrations/registry.py — nearly done

`ralphman/migrations/registry.py` (546 lines) has been split into two
sibling modules following the existing package pattern:

- `ralphman/migrations/core.py` (297 lines) — the core mechanism:
  `MigrationError`/`AheadOfCodeError`/`MigrationFailure`, `Migration`,
  `migration`, `Schema`, `SchemaRegistry`, the default `registry`
  object, `register`/`get_schema`, `DEFAULT_TIMEOUT`. It re-exports the
  helpers (incl. `connect`) from `helpers.py` at the bottom of the
  module so `core.<helper>` keeps working for importers that used the
  monolith (e.g. `board_migrations` calling `migrations.create_index`).
- `ralphman/migrations/helpers.py` (260 lines) — `connect` and the
  schema-change helpers (`add_column`, `drop_column`, `rename_table`,
  `rename_column`, `create_index`, `rebuild_table`) plus the private
  `_quote`/`_table_exists`/`_column_names`/`_column_def`/
  `_rebuild_name`/`_sqlite_version_tuple` utilities.

`registry.py` is deleted. Both modules use the try/except relative-then-
bare import pattern (server runs with `ralphman/migrations/` on
sys.path). `__init__.py` re-exports the full public API unchanged,
keeps `migrations.registry` as a compatibility alias for the `core`
submodule, and aliases `core`/`helpers` under bare names in
`sys.modules` (same pattern as `chat_migrations`/`board_migrations`).

Importers updated: `board_migrations.py`, `chat_migrations.py` (now
`from . import core as migrations`), `ralphman/tests/test_migrations.py`
(patches `_sqlite_version_tuple` on the helpers module; identity test
rewritten for core/helpers), plus doc references in `ralphman/README.md`,
`tools/sqlite_conn.py`, `ralphman/loop/progress_store.py`,
`investigations/slow-python-tests.md`.

`ralphman/migrations/registry.py` removed from the ALLOWLIST in
`tests/test_file_size_guardrail.py`.

## Verification so far

- `ralphman/tests/test_migrations.py`: 35 tests OK.
- `tests/test_file_size_guardrail.py` + `ralphman/tests/test_module_split.py`: OK.
- `ralphman/tests/test_log_exporter.py`: OK.
- `ralphman/tests/test_logs_tokens_consistency.py`: OK (fixed via the
  bare-name `sys.modules` aliasing in `__init__.py`).
- Full suite (`python run_tests.py`): 1556 tests, 1 failure —
  `tools/test_tools_helpers` ("NO TESTS RAN"). Verified pre-existing:
  it fails identically on the stashed (pre-split) tree.

## Done

Re-verified this iteration: `test_migrations.py` (35 OK),
`test_file_size_guardrail.py` + `test_module_split.py` (OK), full suite
(1556 tests, only the pre-existing `tools/test_tools_helpers` failure,
confirmed identical on the stashed pre-split tree). Committed as
`12beed2`. Goal complete.