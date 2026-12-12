# Progress

## Fix: NameError `_CARD_EVENTS` in watch dispatcher

- **Root cause**: `ralphman/watch_dispatcher/core.py` referenced `_CARD_EVENTS`
  and `_FEATURE_EVENTS` in `WatchDispatcher._evaluate_event`, but these
  constants are defined in `ralphman/watch_dispatcher/_common.py` and were
  never imported into `core.py`.
- **Fix**: Added `_CARD_EVENTS` and `_FEATURE_EVENTS` to the
  `from ._common import (...)` block in `core.py`.
- **Verification**: `python -c "import ralphman.watch_dispatcher.core"` succeeds
  and the constants resolve correctly. No test suite exists for
  watch_dispatcher.