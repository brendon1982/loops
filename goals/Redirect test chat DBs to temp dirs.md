# Goal: Redirect test chat databases to temp dirs and clean them up

## Problem

Test runs (and manual smoke tests) leave chat database files behind in the
real data directory `ralphman/data/`:

- `chats.db`, `chats-alpha.db`, `chats-beta.db` — created by the automated
  suite (`ralphman/tests/test_server.py`) because `server.configure()`
  never redirects the data directory.
- `chats-e2echeck.db`, `chats-e2echeck2.db` — created by ad-hoc manual
  smoke runs (`server.py --instance e2echeck ...`).
- `ralphman/data/chats/chat-*.db` — per-chat message DBs created alongside
  the above.

`ralphman/data/` is already gitignored, so this is test hygiene / disk
clutter, not repo pollution — but tests should not write to the live data
directory at all.

## Root cause (from investigation)

1. **`server.configure()` does not relocate the data directory.**
   `DATA_DIR` is a module global fixed at `APP_DIR/data`
   (`ralphman/server.py` ~line 79). `configure(root=..., instance=...)`
   only relocates *workspace* paths (goals, runs, feeder log/pid,
   settings). Every `configure(root=tmpdir)` / `configure(root=tmpdir,
   instance="alpha"|"beta")` call in `test_server.py` therefore creates
   `chats*.db` and the `chats/` subdir in the **real** `ralphman/data/`.
   `ChatStoreShutdownTest._make_store_with_open_connection()` even creates
   real chats and messages through `server.chat_store`.

2. **Import-time side-effect.** `ralphman/server.py` line ~92 executes
   `chat_store = ChatStore(CHAT_DB_FILE)` at module import, so merely
   importing `server` in any test creates the real data dir and catalogue
   DB before any test code can redirect it.

3. **No convention for manual e2e checks.** Ad-hoc smoke runs with
   `--instance <name>` write `chats-<name>.db` into the real data dir and
   nothing cleans them up.

Already clean (do NOT touch): `test_chats.py`, `test_chat_engine.py`,
`test_sse.py`, `test_turns.py` (all use `tempfile.mkdtemp()` +
`ChatStore(catalogue_path)`), `test_chat_endpoints.py` (overrides
`server.CHAT_DB_FILE` after `configure()`), and all JS tests (fake fetch
harness, no SQLite).

## Work to do

### 1. Test-harness fix in `ralphman/tests/test_server.py` (required)

- Add `DATA_DIR` to the `_PATH_ATTRS` save/restore tuple so every test
  class that snapshots/restores server globals also restores `DATA_DIR`.
- In each `setUp` that calls `server.configure(...)`, patch
  `server.DATA_DIR = os.path.join(self.tmpdir, "data")` **before** calling
  `configure()`, so `configure()` computes `FEEDER_LOG`, `FEEDER_PID_FILE`,
  `LOOP_PID_FILE`, `SETTINGS_FILE` and `CHAT_DB_FILE` inside the temp dir.
- Existing assertions in `test_server.py` compare against
  `server.DATA_DIR` (e.g. `os.path.join(server.DATA_DIR, "feeder.log")`),
  so they keep passing when `DATA_DIR` is patched. Verify this.
- `test_settings.py` line ~231 asserts against `loop_settings.DATA_DIR`
  (the settings module's own constant) — leave that alone; only patch
  `server.DATA_DIR`.

### 2. Production change: `data_dir` parameter on `configure()` (preferred over raw global patching)

- Add an optional `data_dir=None` parameter to `server.configure()`.
  When `None`, keep current behaviour (module default `APP_DIR/data`).
  When given, recompute `DATA_DIR` (and everything derived from it) from
  it. Default behaviour must be byte-for-byte unchanged for real runs.
- Update `test_server.py` to pass `data_dir=` instead of monkeypatching
  the global, if this lands. (Option 1 alone is acceptable if this is
  deferred, but the parameter is the durable fix.)

### 3. Make the module-level `chat_store` lazy (removes import-time leak)

- Replace the import-time `chat_store = ChatStore(CHAT_DB_FILE)` with a
  lazy accessor (e.g. a module-level `_chat_store = None` plus a
  `get_chat_store()` that constructs on first use, or construct inside
  `configure()` only). Update all references (`send_chat_message`,
  shutdown paths, tests that read `server.chat_store`).
- **Caution:** `test_chat_endpoints.py` and `test_server.py` assign
  `server.chat_store = ...` directly and read `server.chat_store`. If you
  introduce a getter, either keep `chat_store` as the public attribute
  (set to `None` at import and lazily initialised on first handler use)
  or update every test reference. Do not break the existing
  save/restore pattern in tests.

### 4. Shared test helper (optional polish)

- Add `ralphman/tests/base.py` with a base `TestCase` that:
  - creates a temp dir in `setUp`,
  - snapshots/restores the server globals (including `DATA_DIR`),
  - calls `configure(root=..., data_dir=...)` into the temp dir,
  - closes `server.chat_store` and `shutil.rmtree(..., ignore_errors=True)`
    in `tearDown`.
- Migrate `test_server.py` (and optionally `test_chat_endpoints.py`) to
  it. Keep the migration mechanical — do not change what the tests assert.

### 5. Convention for manual smoke tests (docs only)

- Document in `ralphman/README.md` (or the goal's own notes) that manual
  e2e checks should either:
  - use a throwaway instance name and delete `chats-<instance>.db` plus
    its `chats/chat-*.db` files afterwards, or
  - pass a temp `--data-dir` if a CLI flag is added (only add the flag if
    it is trivial; otherwise docs-only is fine).

### 6. Clean up existing strays

- Delete the leftover files from `ralphman/data/`: `chats-alpha.db`,
  `chats-beta.db`, `chats-e2echeck.db`, `chats-e2echeck2.db`, and any
  `chats/chat-*.db` files that belong to test-created chats (titles like
  "New Chat" / "e2e" / "shutdown test"). **Do NOT delete `chats.db` or
  `data/chats/` entries that correspond to real user chats** — inspect
  titles/contents first; when in doubt, leave them and note it.

## Verification

- `python -m unittest discover -s tests` (in `ralphman/`) — all pass.
- `node tests/run-all.js` (in `ralphman/`) — all pass (should be
  unaffected; JS tests never touch SQLite).
- `python -m unittest discover -s tests` (workspace root) — all pass.
- **Leak check:** record `ls ralphman/data/` before a full test run, run
  both Python suites, then confirm no new `chats*.db` files or
  `data/chats/` entries appeared. This is the acceptance criterion.
- Run the suite twice in a row to confirm no state leaks between runs.

## Risks and caveats (read before implementing)

1. **Windows file locking.** `ChatStore` caches per-chat SQLite
   connections; an open handle prevents deleting the DB file on Windows.
   The store already handles this (`close()`, `close_chat()`,
   `_remove_file` retry loop) — always call `store.close()` in `tearDown`
   before `shutil.rmtree`, and keep using `ignore_errors=True`. If a
   cleanup test fails intermittently on Windows, suspect a leaked
   connection, not the temp-dir logic.

2. **Restore globals even on failure.** If `DATA_DIR` (or any server
   global) is patched in `setUp` and a later step in `setUp` raises,
   `tearDown` may not run. Snapshot the originals **first** (the existing
   `_orig` dict pattern does this) and make `tearDown` tolerant of
   partially-applied state.

3. **Import order.** `server.py` constructs `ChatStore` at import time.
   Patching `server.DATA_DIR` after import is too late for that initial
   construction — the import itself creates `ralphman/data/`. The lazy
   store (item 3) fixes this; if item 3 is deferred, accept that the
   import creates the directory but ensure no *files* are written there
   by tests (the catalogue is only created on first `ChatStore`
   construction — verify whether `ChatStore.__init__` writes anything
   immediately; it calls `_init_catalogue()` which does create the DB
   file, so the lazy change matters for a truly clean leak check).

4. **Don't break real-run behaviour.** `configure()` with no arguments
   must restore the exact current defaults (unsuffixed files under
   `APP_DIR/data`). `test_server.py` has explicit tests for this
   (`test_configure_restores_defaults_without_arguments`,
   `test_no_flags_keeps_defaults`) — keep them green.

5. **`test_chat_endpoints.py` already overrides `CHAT_DB_FILE` after
   `configure()`.** If `configure()` gains `data_dir=`, that test can be
   simplified, but do not change its assertions; it is currently clean
   and passing.

6. **`settings.py` has its own `DATA_DIR`** used by `settings_path()`.
   `configure()` calls `loop_settings.settings_path(instance)` which
   writes into the *settings module's* data dir, not `server.DATA_DIR`.
   Check whether `configure()`/`save_settings()` in tests can still write
   `settings*.json` into the real `ralphman/data/` — if so, either pass
   the temp path explicitly (tests already do this in
   `SettingsEndpointTest`) or extend the fix. Verify with the leak check.

7. **Do not delete real user data.** See item 6 of the work list. The
   current catalogue contains chats titled "New Chat" — inspect before
   removing anything under `data/chats/`.

8. **Keep the change mechanical.** This is a hygiene fix, not a feature.
   Do not refactor `ChatStore`, the server's request handling, or the JS
   harness. If a test needs a behaviour change to pass, stop and
   investigate instead.

## Definition of done

- No automated test run creates or modifies any file under
  `ralphman/data/` (verified by before/after directory listing).
- All three test suites pass, twice in a row.
- `configure()` default behaviour unchanged; new `data_dir` parameter
  documented in its docstring.
- Stray test DBs removed from `ralphman/data/` (real user chats preserved).
- Manual smoke-test convention documented.
