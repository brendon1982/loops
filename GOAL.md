# Test isolation: no test may touch the real data directory

The test suite must never read or write the production data directory
(`ralphman/data/`: `chats.db`, `board.db`, `settings.json`, pid/log
files). Several leaks exist today, and at least one explains a
production incident: a test run interfering with the running server
(SQLite I/O errors on the shared database files, consumer threads
killed, chat renames silently lost).

## 1. Bare `paths.configure()` in tests

`test_server_configure.py` calls `paths.configure()` with no arguments
in several tests (`test_defaults_point_at_server_parent_directory`,
`test_configure_restores_defaults_without_arguments`,
`test_no_flags_keeps_defaults`). `configure()` with no arguments
restores the production defaults: `DATA_DIR` becomes the real
`ralphman/data/`, and it **constructs a real `ChatStore` and
`BoardStore` over the production databases** (opening them, running
migrations, creating WAL files). The assertions are about path
values, but the side effects are real.

Fix: make the default-path assertions run against a sandbox. Options:
(a) monkeypatch `paths.APP_DIR` to a temp dir before the bare
`configure()` so "defaults" resolve inside the sandbox; (b) assert on
the path *strings* without calling `configure()` (compute the expected
values from `APP_DIR` directly); or (c) add a test-only seam to
`configure()` that skips store construction. Prefer (a) or (b); the
seam in (c) must not weaken production behavior.

## 2. `_PATH_ATTRS` snapshot gaps

The per-module `_PATH_ATTRS` tuples differ and several omit attributes
that `paths.configure()` mutates: `BOARD_DB_FILE`, `board_store`,
`coordinator`, `log_exporter`, `pipeline_consumer`, `watch_dispatcher`,
`chat_consumer`, `SERVER_LOG`. A test that calls `configure()` and
restores only its snapshot leaves the un-snapshotted globals pointing
at the temp dir (or, worse, a later test's `configure()` stops a
consumer that a previous test wired). Consolidate: one shared
snapshot helper that captures **every** mutable `paths` attribute
(derive the list from `configure()`'s `global` declarations, or a
single canonical tuple in one helpers module), used by every test
class.

## 3. Default-log leaks

`events_log.get_default_log()` lazily constructs an `EventLog` over
`paths.BOARD_DB_FILE` — the real `board.db` when no test has called
`set_default_log`. Tests that publish without `set_default_log`
(`test_chat_rename.py`, `test_chat_classifier_logging.py`, the
`test_chat_endpoints_*` modules, `test_server_*` modules that exercise
turn completion) write durable rows into the production board
database. Fix: a shared test base (or an autouse fixture in the
helpers) that calls `set_default_log(EventLog(tmpdir board.db))` in
`setUp` and restores/clears it in `tearDown`, for every module that
can reach a publish. Audit with a grep for `publish(` /
`maybe_classify` / `send_chat_message` against the modules that lack
`set_default_log`.

## 4. Guardrail test

Add an enforcement test that fails when any test module writes to the
real data directory: e.g. a suite-wide check that snapshots
`paths.DATA_DIR` before/after each test class, or a filesystem
watchdog on `ralphman/data/` during the test run (the file-size
guardrail test is the precedent for this pattern). Wire it into
`run_tests.py` / `run_tests_parallel.py` so it runs with the suite.

## Tests

- The guardrail test itself (fails when a leak is reintroduced).
- The bare-`configure()` tests keep their assertions but no longer
  touch production paths (assert `paths.DATA_DIR` stays inside the
  sandbox after the test).
- The shared snapshot helper restores every mutable attribute (a test
  that mutates an un-snapshotted attribute and asserts restoration).

## Dependencies

None. Independent of the consumer-durability goals, but it is the
root-cause fix for the incident that motivated them.