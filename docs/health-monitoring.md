# The heartbeat contract

How a subsystem's liveness must be published on the health bus, and
why the contract looks the way it does. This is the cross-cutting view
for subsystem authors; the bus/aggregator mechanics live in
`docs/health.md` and the modules themselves (`src/ralphman/health/`).

## The contract

**A subsystem's heartbeat must be published from the thread that does
its work.** Silence is the aggregator's primary wedge signal
(`health/aggregator.py` flags a quiet subsystem as `wedged` past its
staleness threshold). If the heartbeat is published by a thread that
is *not* the one doing the work — or is only driven by that thread
when it is free — the publisher and the monitored work diverge: the
work can stall while the heartbeat keeps flowing (silence undetected),
or the heartbeat can stall while the work is fine (false `wedged`).

If publishing from the working thread is truly impossible (the work
must be driven by someone else), the payload must carry fields that
make silence interpretable — and must keep publishing even while the
working thread is blocked. Worked example: the scheduler publishes
from its own loop thread, but the actual card work runs on a
short-lived worker (`scheduler.lifecycle.run_in_worker`) that the
scheduler thread blocks on via `worker.join()`. A wedged worker means
a *quiet heartbeat* carrying `loop_worker_alive: true`
(`scheduler/health.py`) — which reads as "the loop worker is wedged",
not "the scheduler thread is wedged". The payload turns ambiguous
silence into a diagnosis.

## Who publishes what today

Verified against the current code. `ThreadedService`
(`src/ralphman/threaded_service.py`) owns the shared pattern: its poll
loop calls `_work_once` and then publishes, so publisher thread ==
monitored thread for every consumer.

| Subsystem | Publisher thread | Monitored thread | Same? | How to read silence |
|---|---|---|---|---|
| `chat-consumer` | own loop (`ThreadedService._run`) | same | yes | consumer thread wedged or dead |
| `card-link-consumer` | own loop (`ThreadedService._run`) | same | yes | consumer thread wedged or dead |
| `watch-dispatcher` | own loop (`ThreadedService._run`) | same | yes | dispatcher thread wedged or dead |
| `log-exporter` | own loop (`ThreadedService._run`) | same | yes | exporter thread wedged or dead |
| `consumer-watchdog` | own loop (`ThreadedService._run`) | same | yes | watchdog pass wedged (note: a wedged watchdog does **not** wedge the consumers — the watchdog revives dead consumer threads via the registry, independent of its own publishing) |
| `scheduler` | loop thread (`ralphman-scheduler`, via `scheduler/health.py`) | card work runs on the `ralphman-loop` worker | coupled by design | quiet heartbeat + `loop_worker_alive: true` ⇒ the loop worker is wedged (scheduler thread blocked in `worker.join()`); quiet heartbeat with no worker ⇒ the scheduler thread itself is wedged |
| `coordinator` | housekeeping thread (`ralphman-coordinator`, via `coordinator/health.py`) | same | yes | housekeeping loop wedged |
| `browser` | dedicated ticker thread (`browser-heartbeat`, `browser/heartbeat.py`) | pool/session maintenance ticks | decoupled by design | browser subsystem unhealthy; check `scheduler_busy` / `current_card_id` in the payload to rule out an operator-driven interpretation — see the worked examples below |

The chat-store flush timer (`chats/store.py`, thread
`chat-store-flush`) does **not** publish a heartbeat — it is not a
monitored subsystem on the bus.

## Two worked examples

### Scheduler: coupled, but designed

The scheduler is one thread, but it runs each card's goal loop on a
separate worker thread and blocks in `worker.join()` until it
finishes. Publishing the heartbeat from the loop thread means the
heartbeat naturally goes quiet for the duration of every card run —
which on its own would look exactly like a wedge. Two design choices
make that readable:

* the heartbeat carries `loop_worker_alive` (a cheap `is_alive()`
  read on the worker thread), so quiet-with-`true` says "the worker
  is wedged, my join is blocked on it" instead of "I am wedged";
* the payload also carries `current_card_id`, so the operator knows
  *which* card's loop is in flight.

The coupling (publisher blocked by the work) is the point: the
heartbeat gap is real work time, and the payload distinguishes
"working" from "wedged".

### Browser: starved by piggybacking, fixed by an independent tick

The browser subsystem's heartbeat originally rode the scheduler's
per-pass `maintenance_hook` — it was published only when the
scheduler ran a pass. But during any goal loop the scheduler thread
is blocked in the worker join, so no passes ran, so **no browser
heartbeats were published** — the aggregator would flag the browser
subsystem as `wedged` for the entire duration of any card run. That
is the contract violation in its purest form: the publisher's cadence
was tied to *someone else's* thread being free, not to the browser's
own state.

The fix was an independent ticker
(`src/ralphman/browser/heartbeat.py`): its own daemon thread ticks every
`tick_interval` seconds on the injected clock, publishes the
heartbeat every tick, and runs one browser reaping pass every
`interval` seconds. The payload always carries `scheduler_busy` (and
`current_card_id` while busy), read from the scheduler's public
liveness surface, so an operator seeing degradation can tell "pool
unhealthy" from contextual load — the same disambiguation principle
as `loop_worker_alive`, mirrored.

Why it matters: a heartbeat piggybacked on another thread's idle
time measures *that thread's* freedom, not the subsystem's liveness.
Silence must mean "my thread is stuck", or the payload must explain
the silence before anyone acts on it.

## Adding a new subsystem: checklist

1. **Publish from the working thread.** If your subsystem has its own
   loop (the usual case), use `ThreadedService` — the base loop
   publishes after every pass. If you must be driven by a separate
   ticker, follow `browser/heartbeat.py`: the ticker publishes every
   tick regardless of whose thread is busy, and the payload explains
   any external context.
2. **Payload = cheap reads only.** In-memory attributes and locks;
   never a database query, network call, or anything that can block.
   The heartbeat itself must never be the thing that wedges.
3. **Best-effort publish that never raises.** A missing bus is a
   no-op; a failed publish is logged at debug with `exc_info=True`
   and swallowed (failure-logging discipline, per AGENTS.md). The
   subsystem's control flow must be identical with or without the
   health bus wired.
4. **Register the subsystem name consistently with the thread-name
   convention.** The established rule: thread named `ralphman-<name>`,
   subsystem `<name>` (`ThreadedService._health_subsystem` strips the
   `ralphman-` prefix; `scheduler`, `browser`, and the consumer
   subsystems all follow it). A reader correlating bus silence with a
   stack dump or thread list should be able to do it by name alone.
5. **A raising pass publishes `degraded` with the error detail and
   keeps looping** (precedent: scheduler, coordinator, and the
   `ThreadedService` loop). Only the thread that actually dies goes
   silent — that is the wedge signal, and it should be the *only*
   thing that produces it.