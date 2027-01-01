# Test database templates

How the Python test suites build throwaway SQLite databases without
paying for a full migration run per test — and the rules that keep the
real `src/ralphman/data/` directory out of the test world.

## Why templates exist

Most test modules need a fresh, fully migrated database per test
(`BoardStore`, `ChatStore`, `ProgressStore`, or whatever `paths.configure()`
would eagerly build). The expensive part is not the file: it is the
migration run (plus, for the board store, the FTS bootstrap and the
`loop_config` seed). Running migrations hundreds of times per suite
dominated the profile — `sqlite3.Connection.execute` was being called
~140k times per run, and the `migrations` + `sqlite_conn.connect`
frames were the top project frames.

The fix is a **pre-migrated template pattern**, extracted into two
shared harness modules:

- `src/ralphman/tests/db_template.py` — the ralphman suite.
- `tools/support/db_template.py` — the tools suites (board-tool tests).

The pattern is the same everywhere:

```
class setup (once)          per test (setUp)                 teardown
---------------------       ----------------------------     ----------------
build template db      ->   mkdtemp subdirectory of the      rmtree test dir
(one migration run)         class temp dir; COPY template    rmtree class dir
                            into it; open store over copy    (tearDownClass)
```

The template is read-only after class setup — tests only ever copy it —
so opening a store over the copy is cheap: `migrate` is a no-op on an
already-current database, and the FTS/seed steps are idempotent checks.
The per-test migration run is genuinely skipped, not just moved.

## Choosing a mixin

| Mixin | Where | Use when | Provides |
|---|---|---|---|
| `BoardTemplateMixin` | ralphman | Tests of a `BoardStore` over a plain file | `self.tmpdir`, `self.board_path`, `self.store` (override `open_store()` to open a different store or return `None`) |
| `ChatTemplateMixin` | ralphman | Tests of a `ChatStore` catalogue (per-chat databases are created lazily inside the copy, so isolation is unchanged) | `self.tmpdir`, `self.catalogue`, `self.store` |
| `GoalTemplateMixin` | ralphman | Tests of the loop's goal database (`ProgressStore`) | `self.tmpdir`, `self.db_path`; the test opens the store itself (`ProgressStore` connects per read/write — nothing long-lived to close) |
| `PathsTemplateMixin` | ralphman **and** tools | `paths`-based API/tool modules that call `paths.configure()` per test (settings store, chat store, path constants all still built per test) | `configure_paths(paths_module, root, ...)` — runs `paths.configure()` (no board store built) and swaps in a template-backed board store |
| `BoardToolTemplateMixin` | tools | Board-tool suites (`test_goal_*.py`, `test_board_*.py`, `test_feature_tools.py`) | `self.workspace`, `self.board_path` (`<workspace>/data/board.db`), `self.store`; opens via `tools.feature_board.board_support.get_board_store` |

Two details worth knowing about the `paths` mixins:

- **Lazy board store.** `paths.configure()` never builds a board
  store: the store is constructed on first use by
  `paths.get_board_store()` (mirroring `get_chat_store()`), so the
  fresh empty file at the configured path is never migrated and no
  eager store is built over it. The per-test template copy is moved
  onto `paths.BOARD_DB_FILE` and a store opened over it is assigned to
  `paths.board_store` — moving (not opening elsewhere) keeps
  `paths.BOARD_DB_FILE`, which `events_log` and other lazily-resolved
  consumers read directly, pointing at the migrated file.
- **`board_file` override.** Modules that use the board database as
  their durable event log can pass their own file name inside `root`
  so the log and any lazily-built `paths` board store stay on separate
  files — both pre-migrated from the same template. With an override,
  `paths.board_store` is left untouched and the opened store is
  returned instead.

The tools harness has one more constraint: it must not import
`ralphman` at module load time (the board tools import `ralphman.board`
defensively), so `ralphman` is imported lazily inside `setUpClass` only,
through the same `get_board_store` entry point the tests use. A failed
template build raises loudly — a class where every test would fail
confusingly is worse.

## The `journal_mode` test seam

`tools/support/sqlite_conn.py` `connect()`/`connection()` accept an optional
`journal_mode` keyword. Production code never passes it; the default
(`None`) keeps the production behaviour (`WAL` + `synchronous=NORMAL`).

- `"OFF"` skips the WAL close-time checkpoint — meaningful only for
  throwaway databases that are never read across processes. Every
  template mixin defaults `template_journal_mode = "OFF"` and threads it
  through the template build and every per-test store.
- **Concurrency exception:** modules whose tests exercise *concurrent
  access* (e.g. `test_coordinator.py`, `test_board_sse.py`) must
  override the class attribute to `None`, keeping the production WAL
  default — `journal_mode=OFF` changes close/checkpoint semantics in
  ways those tests would be testing incorrectly.

## Isolation rules

These are hard rules (AGENTS.md, "Test discipline"); the guardrail below
enforces the mechanical part:

1. **No test may read or write the real `src/ralphman/data/` directory**
   (`chats.db`, `board.db`, `settings.json`, pid/log files). A leaking
   test interferes with the running server: SQLite I/O errors on the
   shared files, consumer threads killed, events silently lost.
2. **Per-test subdirectory.** Every test writes into its own fresh
   subdirectory of the class temp dir; the template itself is read-only
   after class setup. The parallel runner shards modules across
   processes, so nothing may be cached at module level and no test may
   depend on execution order.
3. **Event-log defaults.** Every test base that can trigger a publish
   must set the default event log on *every* `events_log` module object
   production code can bind (top-level, package-qualified twin, any
   alias — separate `_default_log` globals; see
   `coordinator_helpers.py` for the pattern).
4. **`paths` sandboxing.** Use the `paths_snapshot` helpers
   (`snapshot_paths` / `restore_paths`, `PathsSnapshotMixin`) and the
   `journal_mode="OFF"` seam; never call a bare `paths.configure()`
   without sandboxing `APP_DIR` to a temp dir first.

## Guardrail and allowlist policy

`tools/tests/test_db_template_guardrail.py` text-scans the test trees for
modules that call `paths.configure(` or construct a
`BoardStore` / `ChatStore` / `ProgressStore` directly *without* a
template harness marker. Such a module silently re-runs the migrations
per test and the suite regresses; the guard fails. The scan is
deliberately text-only (imports none of the scanned modules, creates no
database) and ignores full-line comments, so explanatory comments about
store construction are not violations.

**The allowlist only shrinks.** A module belongs on it only where
`paths.configure()` / a store constructor is the *subject under test* —
where the reconfiguration or the second store instance is what the test
exercises (e.g. `test_paths_snapshot.py`, `test_board_journal_mode.py`,
`test_server_shutdown.py`). Incidental per-test database setup never
qualifies: migrate it to a harness instead. New entries require removing
an old one; never add an entry as part of an unrelated change.

A sibling guard, `tools/tests/test_no_raw_connect.py`, independently bans raw
`sqlite3.connect` calls in the test trees (both guards derive their
scanned trees from one constant so a new tree is covered by both).

## Adding a new database-touching test

1. Pick the mixin from the table above (tools modules use the
   `tools/support/db_template.py` variants).
2. Subclass it alongside `unittest.TestCase`; call `super().setUp()`
   first.
3. If the module exercises concurrent access, set
   `template_journal_mode = None` on the class.
4. If the guardrail flags the module and the direct store construction
   is genuinely the subject under test, that is the only case where an
   allowlist entry (with a reason comment) is acceptable — and only by
   removing another entry.