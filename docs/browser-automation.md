# Browser Automation — architecture, leases, and the session identity contract

Twelve browser tools (`browser_navigate`, `browser_click`, `browser_click_at`,
`browser_drag`, `browser_scroll`, `browser_resize`, `browser_type`,
`browser_press_key`,
`browser_evaluate`,
`browser_screenshot`, `browser_release`, `browser_status`) are registered
in every agent
registry — chat and loop — so any running agent can drive a headless
Chromium page. This document describes how the
system works and why; the code is the source of truth
(`src/ralphman/browser/`, `tools/support/browser_tools.py`, `tools/core/host_dispatch.py`).

## The unit of browser ownership: the session

The browser package's primary noun is the **session**. A session is
identified by an opaque `session_id` string handed to the tool layer by
whichever host engine dispatches the call. The browser package knows
nothing about what kind of work unit produced that id — it neither
imports nor references the chat or loop modules.

**A session holds one lease.** A *lease* is a bounded claim on one
dedicated browser context for a window of time, created by
`browser_navigate` and ended by `browser_release` or by TTL expiry.
All twelve tools act under the caller's lease; the lease id rides along
in every response envelope.

### Per-host session-id mapping

Each host maps its natural stable id onto the session id:

| Host | Source of the id | Session id |
|------|------------------|------------|
| Chat engine (`src/ralphman/chat_engine/turn.py`) | `run_chat_turn`'s `chat_id` argument | the chat id |
| Loop engine (`src/ralphman/loop/engine.py`) | the scheduler passes the goal id from `loop_runner` | the goal id |

Conventions stated below are written against the contract and read the
same for every host: a chat agent's "turn" and a loop agent's
"iteration" are simply *work the session did*.

## Architecture

```
 host engine (chat / loop)                         browser package
 ┌──────────────────────────────┐        ┌───────────────────────────────┐
 │ maps its stable id to a      │        │  BrowserTools (per session_id)│
 │ session_id, passes it to     │──call──▶   │  owns the lease lookup        │
 │ the dispatcher               │        │        │                        │
 └──────────────────────────────┘        │        ▼                        │
                                         │  SessionManager               │
                                         │   one lease per session_id,   │
                                         │   ownership + sliding TTL     │
                                         │        │ acquire/release      │
                                         │        ▼                      │
                                         │  BrowserPool                  │
                                         │   bounded warm Chromium       │
                                         │   processes (default cap: 3)  │
                                         └───────────────────────────────┘
```

- **`src/ralphman/browser/pool.py` — `BrowserPool`.** A bounded pool of
  warm headless Chromium processes. Processes are spawned lazily on
  first use; an idle unleased process is reaped after its idle TTL so
  idle memory shrinks back to zero. The pool cap is the memory guard:
  when every process is leased and the bounded acquire wait expires, a
  retryable `PoolExhausted` error surfaces — acquire never blocks
  unboundedly.
- **`src/ralphman/browser/session.py` — `SessionManager`.** Turns a session
  into a lease: a claim on one *fresh* browser context taken from a
  pooled process. Enforces ownership (a lease is visible and releasable
  only by the session id that acquired it), the sliding TTL, and
  expiry/reaping of lapsed leases.
- **`src/ralphman/browser/tools.py` — `BrowserTools`.** The twelve tool
  implementations, one cached instance per session id.
- **`src/ralphman/browser/runtime.py`.** The process-wide lifecycle: one
  shared pool and session manager per process, built lazily on first
  use; `shutdown_browser()` at server teardown releases every live
  lease and stops the pool (idempotent; failures logged at debug).
- **`src/ralphman/browser/artifacts.py`.** Screenshot files are written
  under `<OS temp dir>/browser-artifacts/<lease_id>/...` (the root
  comes from the shared `src/ralphman/shared/browser_paths.py` resolver, which
  `tools/file_tools/read_image.py` exempts from its workspace-escape guard).
  A lease's directory is deleted when the lease ends (release or
  reaping) via a best-effort hook in the session teardown path;
  sweeping the temp root for dirs left by crashed processes is a
  deliberate follow-up decision.
- **`tools/support/browser_tools.py` + `tools/core/host_dispatch.py`.** The
  dispatch boundary: registry specs (JSON schemas), the
  session-id/chat-id argument plumbing, and the translation of the
  tool-layer envelope into the normal tool-result channel.

## Lease lifecycle

```
            browser_navigate(url)
                    │
                    ▼
        ┌── no lease held? ──yes──▶ acquire: pool process +
        │                            fresh context, new lease_id
        │                            (PoolExhausted ⇒ retryable error)
        ▼
   ┌─────────── lease active ───────────┐
   │  every tool call: touch() slides   │
   │  the TTL; every response carries   │
   │  lease_id + ttl_remaining_seconds  │
   │                                    │
   │  ends when:                        │
   │   • browser_release  → context     │
   │     closed, process back to pool   │
   │   • TTL of inactivity elapses →    │
   │     reaper closes context; acting  │
   │     on it gives the prescribed     │
   │     "start a new session" error    │
   └────────────────────────────────────┘
```

### Design decisions

1. **Lease-via-navigate.** There is no separate "acquire" tool: the
   first `browser_navigate` either reuses the session's live lease or
   creates one. This keeps the acquire path on the request path where
   it belongs and gives a single entry point back into browsing after
   expiry.
2. **TTL on every response.** Every successful call returns the
   `lease_id` it acted under and `ttl_remaining_seconds` at response
   time. The agent never has to poll `browser_status` to find out
   whether its session is about to lapse.
3. **Contexts per lease, never shared.** Each lease gets a fresh
   `browser.new_context()`: cookies, storage, and cache set in one
   session are invisible to every other session. Processes are merely
   the reusable host; contexts are the isolation boundary.
4. **Bounded wait, retryable exhaustion.** Pool acquisition waits a
   bounded time for a free process; on exhaustion the error is
   flagged retryable so the agent can back off and try again rather
   than treat it as a permanent failure.
5. **Session-id ownership.** A lease is private to the session id
   that created it. Another session that guesses or replays a lease id
   gets a hard ownership error — no silent visibility into someone
   else's browsing. The tool layer enforces this; it is the host's job
   only to map its stable identity onto the session id.
6. **Errors live in the envelope.** A failed call still returns the
   uniform envelope with `ok=False`, a human-readable `error`, and a
   `retryable` flag. Nothing raises through the tool boundary.

## Continuity across work units

A session's lease persists across the host's work units:

- **The TTL is a sliding window.** Every tool call resets the expiry,
  so a session that keeps browsing never lapses under its own activity.
- **The reaper is the backstop.** When work ends without an explicit
  `browser_release`, the lapsed lease's context is closed and its
  process returned to the pool. A session that comes back after the
  TTL simply starts fresh via `browser_navigate`.
- **State is deliberately persistent within a session, and
  deliberately NOT persistent across sessions.** The same session id
  sees the same page, cookies, and DOM from one work unit to the next;
  a different session id (or the same host after expiry) gets a fresh
  context. Do not rely on browsing state surviving a gap longer than
  the TTL.
- **Screenshots are the sanctioned way to carry visual state
  forward.** Files outlive sessions; browser state does not. Before
  ending work with the browser in a meaningful state, capture it with
  `browser_screenshot` — the returned path is readable by the agent's
  own `read_image` tool (the artifacts directory is exempt from the
  read sandbox).

## Conventions for agents using the tools

- At the start of work, check `browser_status` — if you hold a lease
  from earlier work, you'll see where you left off.
- Start (or resume) browsing with `browser_navigate`; every response
  tells you your lease id and remaining TTL.
- Typical flow: **navigate → interact (click / click_at / type /
  press_key / evaluate) → screenshot → release**.
- `browser_click_at` clicks at viewport CSS-pixel coordinates (the
  agent computes them, e.g. from `getBoundingClientRect()`) for
  canvas-style UIs with no meaningful sub-element selectors.
- `browser_drag` performs a coordinate drag (press, stepped pointermove
  travel, release) so canvas apps tracking drag deltas see movement;
  dragging does not scroll — wheel listeners ignore drag events.
- `browser_scroll` dispatches a real wheel event (optionally positioning
  the pointer first so inner scrollable panels receive it); after
  scrolling, previously computed click coordinates shift — recompute
  rects before clicking.
- Interact, then verify: use `browser_evaluate` or a screenshot to
  confirm the page state changed before moving on.
- Before ending work with the browser in a meaningful state, screenshot
  it — files outlive sessions; browser state does not.
- Call `browser_release` when done; it is cheap and idempotent, and it
  returns the process to the pool for other sessions.
- On an expired-lease error, the prescribed remedy is built into the
  message: call `browser_navigate` to start a new session — do not try
  to resurrect the old lease.

## Dispatch plumbing (host side)

The registries (`tools/chat_support/chat_registry.py`, `tools/feature_board/loop_registry_v2.py`,
`tools/chat_support/subagent_registry.py`) append the twelve browser specs from
`tools/support/browser_tools.py`. The dispatcher branch in
`tools/core/host_dispatch.py` accepts a `session_id` keyword (falling
back to `chat_id` for the chat engine's historic argument name) and
routes to `_browser_outcome`, which calls the lazily-imported tool
implementations and converts the envelope to a `ToolOutcome`, carrying
`lease_id`, TTL, and the retryable flag in the outcome metadata. When
a host supplies no identity at all, the call returns a structural error
rather than guessing a lease owner.

Each host maps its own identity onto `session_id`: the chat engine
passes its chat id, the loop engine the scheduler-mapped goal id, and
the subagent runner the per-run `subagent:<run_id>` string (built in
`src/ralphman/subagent/tools_exec.py` and forwarded by `registry_kwargs`
into every dispatch) — so concurrent subagent runs never share a lease.

Best-effort failures inside the browser layer (a failed publish, a
teardown hiccup) are logged at debug per the repo's failure-logging
discipline — the tool envelope remains the user-visible report.