# Progress

## board_watch tool — DONE

- Added `tools/board_watch.py`: `TOOL_SPEC_WATCH` + pure `board_watch()`
  function. Polls the card's column every ~2s (injectable
  `sleep`/`monotonic` for tests), honours `until` (done/failed/any),
  `timeout_s` (default 300, hard max 1800), and an optional
  `cancel_check` callable. Timeout returns the current state with a
  `timed_out: true` marker (not an error); cancellation returns a clear
  "cancelled" result. Output: final card record (column, exit_status,
  error, started_at, finished_at) plus the 5 most recent history rows.
  Read-only; errors are `error: ...` strings.
- Registered in `tools/chat_registry.py` (`BOARD_WATCH_TOOL_SPECS`
  appended to `TOOLS`) and dispatched in `tools/core.py` via a dedicated
  `board_watch` branch (the one board tool that blocks, so it forwards
  `cancel_check`). `board_watch` was already listed in `BOARD_TOOLS`,
  `BOARD_CARD_TOOLS`, and `tools/intent.py`.
- Added `tools/test_board_watch.py` (26 tests): immediate return for
  already-terminal cards, waiting until a simulated move to done/failed,
  timeout path with marker, cancellation path, argument validation,
  unknown-card error, dispatch through the chat registry (including
  cancel_check forwarding), broken-store degradation, and chat-only
  proof (unknown in the loop registry).
- Updated the two registry-name assertions in `tools/test_tools.py` to
  include `board_watch`.

## Verification

- `python -m unittest tools.test_board_watch` — 26 tests OK.
- `python -m unittest discover -s tools -p "test_*.py"` — 303 tests OK.
- `python -m unittest discover -s tests -t .` — 27 tests OK.