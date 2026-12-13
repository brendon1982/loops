# Progress — Goal 37: Surface last-published timestamp on the health screen

## Done

- **Backend**: `HealthAggregator.snapshot()` now includes
  `stale_threshold` (effective seconds) per subsystem view, alongside
  `published_at` and `stale`. Staleness logic and thresholds unchanged.
- **Frontend** (`ralphman/static/js/health-view.js`):
  - Relative time ("3s ago" / "never") is now its own emphasized element
    (`.health-row-ago`, bold, no longer a muted footnote).
  - Absolute local clock time ("22:14:07") shown next to it when
    `published_at` exists (`.health-row-clock`).
  - Staleness headroom shown as "threshold 120s" when the snapshot
    carries `stale_threshold` (`.health-row-threshold`); omitted
    gracefully for older payloads.
  - Stale flag "(stale)" still rendered in warn color, now bold.
- **CSS** (`ralphman/static/css/lists.css`): `.health-row-published` is
  an inline-flex group; `.health-row-ago` bold; clock/threshold muted
  small; `.health-row-stale` warn + bold.
- **Tests**:
  - `test_health_aggregator.py`: new `test_snapshot_carries_stale_threshold`;
    thread-safety key-set assertion updated for the new field.
  - `test_health_api.py`: threshold asserted in fresh and stale cases.
  - `health-view.test.js`: prominence assertion, absolute clock time,
    threshold shown/omitted, prominent "never" for a subsystem with no
    publish; stale-distinct test kept.

## Verification

- `node ralphman/tests/health-view.test.js` — 22 passed.
- `python -m unittest ralphman.tests.test_health_aggregator ralphman.tests.test_health_api` — OK.
- Full suite (`python run_tests.py`): VERDICT PASS — 188 modules / 2255
  Python tests, 20 JS files, 0 failures.