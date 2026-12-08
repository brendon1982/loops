# Goal

Convert settings data access to go through a `SettingsStore` abstraction,
mirroring the pattern already used for chat data access (`ChatStore` in
`ralphman/chats.py`).

## Problem

Settings access today is direct module-level file I/O with no abstraction:

- `ralphman/settings.py` hard-codes paths (`DATA_DIR`, `SETTINGS_FILE`) and
  does raw `open()`/`json.load()` in `load_settings()` and raw
  `tempfile.mkstemp()` + `os.replace()` in `save_settings()`. The only
  "abstraction" is an optional `path` parameter.
- Callers bypass any layer and duplicate path logic:
  - `ralphman/server.py` re-derives the settings path itself (around lines
    124–137) instead of using `settings_path()`, then calls
    `loop_settings.load_settings(SETTINGS_FILE)` / `save_settings(data,
    SETTINGS_FILE)` directly (lines ~390, ~399).
  - `ralph_feeder.py` builds its own path (line ~84) and calls
    `loop_settings.load_settings(SETTINGS_FILE)` directly (line ~172).
- The instance-suffix path building is duplicated in three places
  (`settings.py`, `server.py`, `ralph_feeder.py`) — a consistency risk.

## Fix

Introduce a `SettingsStore` class in `ralphman/settings.py`, following the
`ChatStore` conventions (duck-typed contract documented in the class
docstring; constructor accepts path configuration; no ABC needed at this
scale):

1. **Add `SettingsStore`** with a constructor taking an optional
   `path` (defaulting to the current `SETTINGS_FILE` behaviour, including
   instance suffix support via `settings_path()`), and methods:
   - `load() -> dict` — replaces `load_settings()`
   - `save(data) -> dict` — replaces `save_settings()` (keep the atomic
     write via tempfile + `os.replace`)
   - `path` attribute exposing the resolved file path
2. **Centralise path derivation**: the store resolves its own path from an
   optional `instance` argument using the existing `instance_suffix()` /
   `settings_path()` helpers. Remove the duplicated suffix logic in
   `server.py` and `ralph_feeder.py` so all path building goes through the
   store (or `settings_path()`).
3. **Update callers**:
   - `ralphman/server.py`: construct the store lazily (mirroring
     `get_chat_store()`), honour a directly-assigned module-level store for
     test injection, and rebuild it on instance switch (closing nothing —
     settings are stateless files, but the path must be re-resolved).
   - `ralph_feeder.py`: construct a store for the instance and use
     `store.load()` before every loop.
4. **Keep the module-level functions** `load_settings()` / `save_settings()`
   as thin wrappers delegating to a default `SettingsStore` (or remove them
   if all callers are migrated — prefer removal if the migration is clean,
   since the goal is to eliminate the unabstracted path).
5. **Leave `validate_settings()`, `default_settings()` and
   `build_ralph_args()` as-is** — they are pure functions, not data access.

## Acceptance criteria

- All settings reads and writes go through `SettingsStore`; no caller
  performs raw file I/O on the settings file or hand-builds the settings
  file path.
- Instance-suffixed settings paths are derived in exactly one place.
- Behaviour is unchanged: defaults, validation errors, atomic save, and
  per-instance settings files all behave as before.
- `ralphman/tests/test_settings.py` is updated/extended to cover the store
  (load defaults, save round-trip, corrupt file error, instance paths), and
  existing server/feeder tests still pass.
- The full Python test suite passes (`ralphman/tests` and
  `test_ralph_feeder.py`).
