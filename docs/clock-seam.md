# The clock seam

How production timing and wait behaviour routes through an injectable
clock (`src/ralphman/shared/clock.py`) so tests never pay for real sleeps — and the
guardrail that keeps the rule intact.

## Why the seam exists

Test modules that exercise deadlines, backoff, retry loops, or poll
loops either called `time.sleep()` directly (the suite paid real
wall-clock time — one read_image module alone cost ~61 seconds) or
patched `time.sleep` globally (a process-wide monkeypatch that leaks
across modules and races other threads). Both approaches make timing
untestable and uncontrolled.

The fix is a minimal clock protocol in `src/ralphman/shared/clock.py`: every
production timing site takes a clock object, defaults to `RealClock`,
and tests inject a virtual clock instead. `RealClock` is a thin
delegation to the `time` module, so migrating a site from
`time.sleep(x)` to `clock.sleep(x)` is byte-identical in production —
the seam changes no observable behaviour.

The protocol lives in `src/ralphman/shared/` (imported under the flat
`shared` name) because the dependency direction is one-way (`ralphman`
imports `shared`, never the reverse), so `shared` is the only home both
halves of the codebase can use without a cycle.

## The protocol

Three primitives, nothing more:

| Method | Meaning | `RealClock` delegation |
|---|---|---|
| `now() -> float` | Wall-clock seconds since the epoch | `time.time()` |
| `monotonic() -> float` | Steady seconds for durations | `time.monotonic()` |
| `sleep(secs)` | Block for at least `secs` | `time.sleep(secs)` |

There is deliberately no `advance()` or virtual-time machinery in the
production protocol — virtual time is a test concern (see
`FakeClock` below). Implementations must be safe to share across
threads; `RealClock` inherits the stdlib's thread safety.

Two access helpers round out the module:

- `get_clock()` — the process-wide clock, a lazily-cached `RealClock`.
  Use it when a module has no constructor to thread a clock through.
- `set_clock(clock)` — override the process-wide clock (pass `None` to
  reset). Intended for tests; not thread-safe for concurrent
  reconfiguration, so call it during setup only.

## The test double: `FakeClock`

`src/ralphman/shared/testing.py` holds `FakeClock`, the test-side implementation:

- **Virtual time only moves via `advance(secs)`.** `now()` and
  `monotonic()` share the same virtual base; `advance()` refuses to go
  backwards (`ValueError`).
- **`sleep()` returns instantly and records the duration** in `.sleeps`,
  so tests assert on "waited at least X" (`total_slept()`,
  `waited_at_least(x)`) without waiting.
- **Thread safety:** all state is guarded by a lock, so flush/poll
  threads may call `sleep()`/`now()`/`monotonic()` concurrently while
  the test body calls `advance()`. Each reading takes one snapshot
  under the lock, so a concurrent `advance` cannot split it.

### The advancing-sleep pattern

A pure recording `FakeClock` returns from `sleep()` instantly, so a
thread that loops on the clock (`while clock.now() < deadline:
clock.sleep(0.01)`) busy-spins forever without real time passing. Two
established patterns solve this:

1. **Advancing sleep** — wrap `clock.sleep` so each call also advances
   virtual time, burning the deadline instantly:

   ```python
   clock = FakeClock()
   plain_sleep = clock.sleep

   def advancing_sleep(seconds):
       plain_sleep(seconds)
       clock.advance(seconds)

   clock.sleep = advancing_sleep
   # ... inject `clock`, run the code under test ...
   ```

   Used in `src/ralphman/tests/test_sse.py` and
   `src/ralphman/tests/watch/test_watch_dispatcher_clock.py`.

2. **Cooperative fake** — `src/ralphman/tests/read_image_helpers.py`'s
   `CooperativeFakeClock` sleeps a tiny real slice per virtual step, so
   a polling thread makes progress against real time a bounded number
   of times instead of millions. Time stays virtual; the test just
   cannot be instantaneous.

## Production sites

| Site | Seam style | What runs on it |
|---|---|---|
| `src/ralphman/consumers/watchdog.py` | module-level `_clock` + `set_clock()` | rate-limit gate for subsystem restarts (`WATCHDOG_INTERVAL`); tests inject via `set_clock()` and reset with `set_clock(None)` in cleanup |
| `src/ralphman/processes.py` | `get_clock()` | consumer drain deadline |
| `src/ralphman/chat_support/turns.py` | `get_clock()` | `wait_all` thread-join deadline |
| `src/ralphman/sse.py` (`_pull_event`) | `clock=` parameter, default `RealClock()` | heartbeat deadline slices |
| `src/ralphman/board/db.py`, `board/__init__.py`, `chats/store.py` | constructor-injected `clock`/`_clock` attribute | retry/backoff sleep loops |
| `src/ralphman/chats/messages.py` | class attribute `_clock` (flush timer) | flush-interval sleep slices |
| `src/ralphman/loop/progress_store.py` | constructor-injected `clock` | busy-retry deadline loop on locked databases |
| `src/ralphman/watch_dispatcher/core.py` (+ `delivery.py`) | constructor-injected `self.clock` | wait-for-worker-exit poll loop |
| `src/ralphman/shared/anthropic_client.py`, `src/ralphman/shared/api_client.py` | `clock=` parameter (`sleeper`) | exponential backoff sleep |
| `tools/file_tools/run_command.py`, `tools/core/dispatch.py` | `clock=` parameter forwarded through dispatch | command deadline / elapsed measurement |

The rule of thumb: a constructor parameter when the object already
takes dependencies, a module-level clock with a `set_clock()` reset
when the site is module-scoped, and `get_clock()` when there is
nothing to thread through.

## The guardrail

`tools/tests/test_no_direct_time_calls.py` scans the production trees
(`ralphman`, `shared`, `tools`, `loop`) for direct `time.sleep(` and
`time.monotonic(` calls and fails on any offender.

- **Scope is timing/wait behaviour.** `time.time()` used for
  *timestamp stamping* (board cards, log export) is out of scope by
  design — the needles do not include it, and a text scan cannot
  cleanly separate stamping from timing at a site.
- **Test files are excluded** (`test_*` files, `tests/`/`test/`
  trees): test helpers deliberately poke at real time (settle windows,
  cooperative fakes) and follow their own conventions.
- **Allowlist policy: shrink-only.** Every entry must carry a reason.
  The only permitted entry is the seam itself (`src/ralphman/shared/clock.py` —
  `RealClock`'s delegation to `time` is the module's whole purpose).
  A future legitimate timing site earns a documented allowlist entry,
  not a weakened scan.

## The rule

**Production timing code never calls `time.sleep()` or
`time.monotonic()` directly.** All blocking waits and deadline loops go
through the clock seam; tests inject a `FakeClock` (or one of the two
patterns above) instead of patching `time` globally or paying real
wall-clock time. `time.time()` remains acceptable for pure timestamp
stamping.

## Measured runtime win

Baselines were taken before the seam landed (pre-seam suite profile);
the "after" column is `investigations/python-profiling/per_test_driver.py`
re-run after the migration (per-test wall-clock sums; the driver runs
each module in its own subprocess and times every test).

| Measurement | Before | After |
|---|---|---|
| `test_read_image_integration` module | 61.3 s | 1.34 s |
| watchdog module (`test_consumer_watchdog`) | 4.8 s | 0.62 s |
| `test_scheduler` module | 10.3 s | 3.20 s |
| `test_scheduler_crash_stamp` test | 5.1 s | 0.93 s |
| Whole ralphman suite (sum of per-test times) | — | 126.1 s (1167 tests) |

The suite's remaining slow spots (coordinator rollup/recovery,
dispatcher tests) no longer include real-sleep cost.

See also: `docs/test-waits.md` (the test-side wait rule that pairs
with this seam), `docs/test-db-templates.md` (the companion test-speed
work), `investigations/python-profiling/README.md` (the profiling
toolkit used for these numbers).