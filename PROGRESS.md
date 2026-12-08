# Progress

## SettingsStore abstraction — COMPLETE

### Done

1. **`ralphman/settings.py`**: Replaced the module-level `load_settings()` /
   `save_settings()` functions with a `SettingsStore` class (duck-typed
   contract documented in the docstring, mirroring `ChatStore`):
   - Constructor takes optional `path` or `instance`; when no path is given
     the path is derived via `settings_path(instance)` (the single place
     instance-suffixed settings paths are built).
   - `load() -> dict` (defaults on missing file, ValueError on corrupt),
     `save(data) -> dict` (validate + atomic tempfile/`os.replace` write),
     and a `path` attribute.
   - `validate_settings()`, `default_settings()`, `build_ralph_args()`
     untouched. The old unabstracted functions were removed (migration was
     clean, per the goal's preference).

2. **`ralphman/server.py`**:
   - Removed the module-level `SETTINGS_FILE` constant and the duplicated
     suffix logic for the settings path.
   - Added a lazily-constructed `settings_store` + `get_settings_store()`
     mirroring `get_chat_store()`; honours direct assignment for test
     injection.
   - `configure()` rebuilds the store with the new data-dir/instance path
     (nothing to close — settings are stateless files).
   - `get_settings()` / `save_settings()` now delegate to the store.

3. **`ralph_feeder.py`**:
   - Removed the module-level `SETTINGS_FILE` constant; `configure()` now
     builds a `SETTINGS_STORE` (path derived through the store).
   - `load_loop_settings()` calls `SETTINGS_STORE.load()`; the instance log
     line uses `SETTINGS_STORE.path`.

4. **Tests updated**:
   - `ralphman/tests/test_settings.py`: `LoadSaveSettingsTest` replaced by
     `SettingsStoreTest` covering load defaults, save round-trip, corrupt
     file error, invalid-save isolation, `path` attribute, default/instance
     path derivation, per-instance isolation, and directory creation.
   - `ralphman/tests/test_server.py` and `test_chat_endpoints.py`:
     `_PATH_ATTRS` now saves/restores `settings_store` instead of
     `SETTINGS_FILE`; path assertions use `server.settings_store.path`.
   - `test_ralph_feeder.py`: all `SETTINGS_FILE` injections replaced with
     `SETTINGS_STORE` (a `SettingsStore` instance); suffix assertions use
     `SETTINGS_STORE.path`.

### Verification

- `python -m unittest ralphman.tests.test_settings` — 40 tests OK
- `python -m unittest ralphman.tests.test_server` — 26 tests OK
- `python -m unittest ralphman.tests.test_chat_endpoints` — 17 tests OK
- `python -m unittest test_ralph_feeder` — 27 tests OK
- `python -m unittest discover -s ralphman/tests -p "test_*.py"` — 158
  tests OK
- Grep confirms no remaining callers of `load_settings`/`save_settings`
  and no hand-built settings paths outside `settings.py`.

All acceptance criteria met.