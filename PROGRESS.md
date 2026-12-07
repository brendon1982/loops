# Progress

## State

Goal achieved: README.md now contains RalphMan instructions.

Changes:
* Added a `## RalphMan` section to `README.md` (after the feeder section)
  describing what RalphMan is (dependency-free web UI for goals CRUD,
  feeder control, live logs) and how to launch it
  (`cd ralphman && python server.py`, `--port` flag, or the
  `ralphman.cmd` / `ralphman.sh` launchers, then open
  http://127.0.0.1:8000).
* Added `ralphman/` to the Files table.

Verification:
* `grep -i ralphman README.md` shows the new section and table entry.

## Next

None — goal achieved.
