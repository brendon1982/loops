# Progress — Goal 32 (consumer_watchdog health publishing)

## Status: DONE — ready to commit

Changes:
- `ralphman/consumer_watchdog.py`: `ConsumerWatchdog.__init__` accepts
  `health_bus`; added `_health_data()` publishing `restart_count`,
  `last_restart`, `registered_services`, `monitored_lag` (max cursor
  lag across registered consumers via the default event log; lookup
  failures degrade to `None` and log at debug). Module docstring
  updated. `watchdog_status()` KEPT (it is wired:
  `scheduler_service/status.py` surfaces it as `watchdog`) — the
  heartbeat is the bus-side twin, not a replacement.
- `ralphman/scheduler_service/services.py`: `start_watchdog()` builds
  the health aggregator and passes `paths.health_bus` to the watchdog.
- New test module `ralphman/tests/test_consumer_watchdog_health.py`
  (7 tests): expected keys on a pass, restart counters, monitored lag,
  degraded detail, no-bus no-op, broken bus swallowed, thread loop
  publishes per pass.

Verification:
- `python -m unittest ralphman.tests.test_consumer_watchdog_health` — OK
- `python -m unittest ralphman.tests.test_consumer_watchdog` — OK
- Full parallel suite: PASS (2233 tests, 0 failures)

Next step: commit with a message documenting the watchdog_status()
decision (kept, not replaced).