# Goal

Fix the issue outlined in `investigations/feeder-log-lag-during-rel-loop.md` Using the runPython unbuffered environment variable option.

## Acceptance criteria
- The output of the RALPH loop is visible in the UI on every pole as it is written.
- Clearing the log from the UI should clear the feeder.log.