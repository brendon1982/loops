# Progress

## Iteration 1 (complete)

Implemented the full GOAL.md work list:

1. **`server.configure()` gains `data_dir=None`** (`ralphman/server.py`).
   When given, `DATA_DIR` is recomputed from it and all derived paths
   (`FEEDER_LOG`, `FEEDER_PID_FILE`, `LOOP_PID_FILE`, `SETTINGS_FILE`,
   `CHAT_DB_FILE`) are built inside it. `SETTINGS_FILE` is now computed
   directly from `DATA_DIR` + instance suffix instead of
   `loop_settings.settings_path()` (which wrote into the settings module's
   own data dir). Default behaviour (no args) is unchanged:
   `APP_DIR/data`, unsuffixed files. Docstring documents the parameter.
2. **Lazy `chat_store`**: module-level `chat_store = None` plus
   `get_chat_store()` which constructs on first use. All internal
   references (`list_chats`, `create_chat`, `get_chat`, `delete_chat`,
   `send_chat_message`, `_serve_sse`, `/stop` handler) now go through
   `get_chat_store()`. `import server` no longer creates `ralphman/data/`.
   `server.chat_store` remains a public attribute tests can replace.
3. **`--data-dir` CLI flag** added to `main()` and passed to `configure()`.
4. **`tests/test_server.py`**: `DATA_DIR` added to `_PATH_ATTRS`; every
   `configure(root=...)` call now passes `data_dir=<tmpdir>/data`; new
   tests for `data_dir` relocation and instance suffixing; settings tests
   no longer need to override `SETTINGS_FILE` manually.
5. **`tests/test_chat_endpoints.py`**: simplified to use
   `configure(root=..., data_dir=...)` instead of overriding
   `CHAT_DB_FILE`/`chat_store`; `tearDown` tolerates `chat_store is None`.
   Assertions unchanged.
6. **README.md**: documented the manual smoke-test convention
   (`--data-dir` / throwaway instance + cleanup list).
7. **Stray cleanup**: deleted `chats-alpha.db`, `chats-beta.db`,
   `chats-e2echeck.db`, `chats-e2echeck2.db`, the 14 "shutdown test"
   catalogue entries + their `data/chats/chat-*.db` files, the two "e2e"
   chat DBs, and one orphan empty chat DB. **Preserved** the real user
   chat `chat-fb0319f3866a404a840c6d7a7d788964.db` (real conversation
   about tools/context window) and its catalogue entry in `chats.db`.

## Verification done

- `python -m unittest discover -s tests` in `ralphman/`: 153 tests OK,
  run twice in a row.
- Leak check: `ls data/` before/after two full suite runs — identical,
  no new `chats*.db` or `data/chats/` entries.

## Iteration 2 (complete)

Remaining verification from iteration 1, all run and passing:

- `node tests/run-all.js` in `ralphman/`: 11/11 test files passed.
- `python -m unittest discover -s tests` at workspace root: 22 tests OK.
- `python -m unittest discover -s tests` in `ralphman/`: 153 tests OK,
  run twice in a row, with before/after `ls data/ data/chats/` diff
  showing no new files (NO LEAK on both runs).

Optional polish (GOAL item 4, shared `tests/base.py`) intentionally
skipped — the mechanical `data_dir=` migration already achieves the
hygiene goal.

Goal fully achieved; committed.