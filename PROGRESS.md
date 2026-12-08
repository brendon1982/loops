# Progress

## Iteration summary (data-folder migration) — COMPLETE

### Done
- `ralphman/chats.py`: catalogue DB defaults to `ralphman/data/chats.db`;
  per-chat DBs live in `ralphman/data/chats/chat-<id>.db`; `ChatStore`
  creates both directories.
- `ralphman/settings.py`: `DATA_DIR` added; `SETTINGS_FILE` /
  `settings_path()` point at `ralphman/data/settings*.json`; `save_settings`
  creates the directory.
- `ralphman/server.py`: `DATA_DIR = APP_DIR/data`; `FEEDER_LOG`,
  `FEEDER_PID_FILE`, `LOOP_PID_FILE`, `CHAT_DB_FILE` all under it;
  `configure()` creates the data dir and uses it for instance-suffixed files.
- `ralph_feeder.py`: `configure()` writes `loop*.pid` and `settings*.json`
  into `ralphman/data/` (creates the dir).
- Tests updated: `test_server.py`, `test_chats.py`, `test_settings.py`.
- Migrated existing data: `chats-alpha.db`, `chats-beta.db`, `feeder.pid`,
  `loop.pid`, `settings.json` moved into `ralphman/data/`.
- `.gitignore`: old per-file entries replaced with `ralphman/data/`.
- Stale locked files `ralphman/chats.db` and `ralphman/feeder.log` deleted
  (lock released this iteration).
- Docs updated:
  - `README.md`: instance file locations now reference `ralphman/data/`.
  - `ralphman/README.md`: settings location and Layout section now describe
    the `data/` folder (settings.json, feeder.log, feeder.pid, loop.pid,
    chats.db, data/chats/).

### Test results (all run and passing, this iteration)
- `ralphman` python tests: 86 OK
- `test_ralph_feeder.py`: 27 OK
- root `tests/`: 22 OK
- `tools` tests: 55 OK
- `ralphman/tests/run-all.js` (node): 8/8 files, 13 passed

### Remaining
- None. Goal fully achieved and verified.
