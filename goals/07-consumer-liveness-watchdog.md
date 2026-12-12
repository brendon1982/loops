# Consumer liveness watchdog: dead consumer threads must be revived

A consumer thread that dies for any reason (the ack-hardening goal
covers the known cause; a future bug or an OS-level failure can still
kill one) is never restarted. `ThreadedService.start()` refuses to
start a second thread while the first is alive, and nothing ever
checks whether the thread is alive after it exits. The result is a
silent, permanent stall: the durable queue accumulates rows, the
cursor freezes, and user-visible features (chat auto-rename, watch
notifications, pipeline runs) stop working with no error surfaced
anywhere except one critical log line at death time.

## 1. Registry of live consumers

Maintain a process-wide registry of started `ThreadedService`
instances (the four subsystems: chat consumer, watch dispatcher,
pipeline consumer, log exporter — plus the scheduler if it shares the
machinery). Registration happens in `start()`; deregistration in
`stop()`. The registry must be safe under concurrent start/stop.

## 2. Watchdog pass

A periodic check (a `ThreadedService` of its own, or a hook on the
scheduler's existing tick — decide and document) that walks the
registry and, for any registered service whose thread is not alive
and whose stop event is not set:

- logs a critical record naming the subsystem and that it is being
  restarted,
- restarts the thread (reusing `start()` semantics: fresh thread,
  same instance, cursor state preserved in the durable log so no row
  is skipped or double-processed beyond the at-least-once contract).

The watchdog must never restart a service that was deliberately
stopped (stop event set), and must not stack restarts (check liveness
before restarting, and rate-limit: at most one restart per interval
per subsystem, with escalating logging if it keeps dying).

## 3. Startup hygiene

On server start, after consumers are wired, run one watchdog pass so
a consumer that died during a previous shutdown race is revived
immediately rather than after the first interval.

## 4. Observability

Expose the watchdog's verdict somewhere diagnosable: at minimum the
critical log on restart; ideally a counter or status field readable
from the existing diagnostics surface (e.g. the scheduler status or a
health endpoint) so "consumer stalled" is visible without reading
logs.

## Tests

- Kill a consumer thread artificially (raise `BaseException` from the
  work pass with the fatal policy, or join-and-clear the thread
  reference): the watchdog restarts it within one interval and the
  queued job is processed.
- A deliberately stopped service is NOT restarted.
- Repeated deaths are rate-limited (no restart storm).
- The registry deregisters on stop (no leak across test classes).

## Dependencies

Depends on the consumer-loop ack-hardening goal (the known thread-killer
is fixed there; this goal is the safety net for everything else).