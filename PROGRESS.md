# Goal 75: Global thread excepthook — DONE

## What was built

- **`ralphman/logging_setup.py`**: added `install_excepthook()`. It sets
  `threading.excepthook` to a hook that logs every unhandled thread
  exception at CRITICAL via the `ralphman.excepthook` logger, including
  the thread name and full traceback (`exc_info=(type, value, tb)`).
  The hook body is wrapped in a defensive try/except so a broken logger
  can never crash the process further. The hook only logs — Python's
  default behavior (thread dies) is unchanged.
- **`ralphman/server.py::main()`**: calls `logging_setup.install_excepthook()`
  immediately after `setup_logging()`, before any subsystem starts.
- **`ralphman/tests/test_excepthook.py`** (4 tests):
  - a crashing thread produces a CRITICAL record containing the thread
    name, exception type, message, and traceback;
  - the hook does not re-raise (thread dies quietly);
  - the hook never raises even when the logger itself explodes;
  - a thread object whose `name` access raises still logs (falls back
    to `"?"`).

## Verification

- `python -m unittest tests.test_excepthook` — 4/4 OK.
- Full suite (`python run_tests.py`): 144 modules, 1882 tests, 0
  failures; js 18 files, 0 failed. (One earlier run had a
  `test_board_sse` timing flake that passes in isolation and on rerun;
  unrelated to this change.)
