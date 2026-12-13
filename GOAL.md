# Goal 3 — Roll out the fail-fast network guard to the remaining suites

## Problem

`tests/network_guard.py` exists and implements the right pattern: block
`socket.create_connection` in `setUpModule`, restore the real function
in `tearDownModule`, so a missed mock fails the test immediately
instead of hanging until the harness timeout or silently hitting the
configured API.

But it is only installed in the `tests/` suite (the loop-program
tests). The two suites that are closest to production model code have
**no guard at all**:

- `ralphman/tests/` — chat engine, classifier, consumers, coordinator,
  scheduler, server tests. Several of these construct services whose
  defaults reach `shared.api_client` (see the boundary-seam goal).
- `shared/tests/` — `test_api_client.py` tests the real transport
  module; it patches `urllib.request.urlopen` per test, but a missed
  patch currently means a real HTTP call.

Per AGENTS.md, every test module that can reach the network must
install the guard per module (the parallel runner isolates modules
into separate processes, so a single global tripwire cannot cover
them). The guard implementation itself is shared, not reimplemented.

## What to do

### 1. Make the guard importable from the other suites

`tests/network_guard.py` imports `ralph` at module level (for its
self-test class) and lives under the `tests` package. The
`ralphman/tests/` suite runs with `ralphman/` as the discovery root
and is not an importable package in the same way, and `shared/tests/`
is a separate tree. Options, in order of preference:

- Move (or copy) the guard into a location both suites can import
  without dragging in `ralph` — e.g. a small `network_guard.py` at the
  repository root or under `shared/`, with the `ralph`-dependent
  self-test (`NetworkGuardTests`) staying in `tests/` or moving with
  it. Keep exactly one implementation of the blocking function; the
  per-module requirement is about *installation*, not duplication.
- Whichever location is chosen, `tests/network_guard.py` must keep
  working for the existing `tests/` modules (they import
  `setUpModule`/`tearDownModule` from it) — re-export if needed.

### 2. Install the guard in every test module that can reach the network

Add `from <guard> import setUpModule, tearDownModule` (or the local
equivalent) to each test module in `ralphman/tests/` and
`shared/tests/` that can reach the network — in practice, every module
that imports or constructs anything touching `shared.api_client`,
`chat_engine`, `chat_classifier`, `agent.runner`, `loop.engine`, or
the HTTP-server test helpers. Modules that are provably offline (pure
string/format tests, JS-only helpers) do not need it.

Be careful with the HTTP-server test modules (`test_events_api.py`,
`test_coordinator_api.py`, `test_chat_endpoints_*`, `test_board_api_*`,
`test_features_api.py`, `test_pipeline_api.py`, `test_server_static.py`,
`test_board_sse.py`): they make **loopback** requests to their own
`ThreadingHTTPServer`. The guard blocks `socket.create_connection`,
which loopback connections also use — so either exempt loopback in the
guard (block only non-loopback addresses) or do not install the guard
in modules that legitimately serve loopback HTTP. Decide deliberately
and document the choice in the guard's docstring; the goal is to block
*egress to the configured API*, not to break the in-process test
servers.

### 3. Verify

- Narrowest first: run a sample of guarded modules in each suite.
- Then the full suite (`python run_tests.py`) — green, test count
  unchanged. No test may be deleted, skipped, or weakened.
- Sanity-check the guard actually fires: temporarily point a fake at a
  real connection in a scratch test and confirm the fast failure.

## Acceptance criteria

- Exactly one implementation of the blocking function; installed
  per-module in every `ralphman/tests/` and `shared/tests/` module
  that can reach the network.
- Loopback-serving test modules either keep working or are explicitly
  exempted, with the rationale documented.
- Full suite green, test count unchanged.
