# Goal 65: Consolidate _fmt_time into a single home

`dup_lint.py` flagged `_fmt_time()` as byte-identical across three
files:

- `tools/feature_tools.py`
- `tools/goal_comment.py`
- `tools/goal_support.py`

The consolidation pattern is already established in this area:
`tools/feature_pipeline_tools.py` and `tools/feature_watch.py` import
`_fmt_time` from `tools.feature_tools`. This goal brings the other two
copies into that pattern.

## Budget

Maximum 10 iterations, 50 steps per iteration. This is a two-file
change; do not spend iterations beyond the steps below.

## What to do

### 1. Verify the copies are identical

Diff the three definitions. They should be byte-identical (same
docstring, same `time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(...))`
body, same `(ValueError, OSError)` fallback). If any differs, stop and
report.

### 2. Pick the home and migrate

`tools/feature_tools.py` is the established home (two modules already
import from it). In `goal_comment.py` and `goal_support.py`:

- Delete the local `_fmt_time` definition.
- Import it: `from tools.feature_tools import _fmt_time`.
- Check for import cycles first: if `feature_tools` imports anything
  from `goal_comment` or `goal_support` (directly or transitively),
  the import must go the other way — move `_fmt_time` to a small
  shared module (e.g. `tools/time_format.py`) and have all five
  consumers import from there instead. Choose whichever direction
  keeps the dependency graph acyclic with the smallest change.

### 3. Verify

- Run the tools tests first (narrowest): `tools/test_tools.py` and any
  test modules covering goal_comment / goal_support / feature_tools.
- Run the full Python suite: `python run_tests.py --python-only`.
- Run `python dup_lint.py` and confirm the three-member `_fmt_time`
  group is gone.

## Constraints

- Pure refactor: no behavior changes, no API changes. Existing imports
  of `_fmt_time` from any of the three modules must keep working
  (re-export if needed).
- Test count unchanged; all tests must pass.
