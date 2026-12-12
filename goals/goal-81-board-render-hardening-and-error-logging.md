# Goal 81 — Board render hardening + client-side error logging

## Context

A user hit this in the board UI when selecting a card:

```
Failed to execute 'appendChild' on 'Node': parameter 1 is not of type 'Node'.
```

shown bottom-left via `setMessage(err.message, "error")` into `#board-message`
(`view-board.html`). The browser console showed **nothing** — the failure
happened in a render path whose catch blocks discard the stack trace, and the
event dispatcher's `console.error` (`events.js:71`) only fires for SSE event
handlers, not for render/refresh paths.

Root-cause candidates (all share the same weakness — guards check falsy, not
`instanceof Node`):

- `board-goal-dialog.js:73-76` and `:109-110` — `buildEventNode(...)` result
  appended to `el.goalEvents` with only a falsy guard.
- `board-pipeline.js:320-330` — `appendPipelineEvent` same pattern.
- `board-helpers.js` `buildEventNode` / `buildToolCallBubble` /
  `buildEventWrapper` — any builder can return a non-node (or throw
  mid-construction) on an unexpected payload shape.
- `dom.js` `h()` (`:26-46`) — appends any non-null child without checking it
  is a Node; a builder returning a string/object instead of a node produces
  exactly this DOMException.

## What to do

### 1. Harden the append sites

- Add a small shared helper (e.g. `isNode(value)` in `dom.js` or
  `board-helpers.js`): `value instanceof Node`.
- Guard every `appendChild` of a *builder-produced* value:
  - `board-goal-dialog.js:73-76`, `:109-110`
  - `board-pipeline.js:320-330` (`appendPipelineEvent`)
  - `dom.js` `h()` child loop — skip (and warn-log) non-Node children instead
    of throwing.
- On a rejected value: log the failure (see §2) and skip the append — one bad
  event must not kill the whole dialog render.

### 2. Client-side error logging (the missing piece)

The console was empty because nothing logs render failures. Add:

- A `logClientError(context, err)` helper (in `dom.js` or a new small module)
  that does `console.error("[board] " + context, err)` — full stack trace,
  always.
- Call it from every `catch (err) { setMessage(err.message, "error") }` site
  in `board.js` (lines ~400-490, ~633, ~691) and the dialog/pipeline modules,
  with a context string naming the operation (e.g. `"board refresh"`,
  `"goal dialog render"`, `"pipeline render"`).
- Keep the user-facing message as-is (one line, no stack in the UI); the
  stack goes to the console only.

### 3. Message improvements

- When a render error is caught, include a short hint in the board message,
  e.g. `setMessage("Render failed: " + err.message + " (see console)", "error")`
  — or keep the message and rely on the console log; either is fine, but the
  user must be able to connect the two.
- Ensure `setMessage("")` clears the error state on the next successful
  render (already the pattern at `board.js:400,462,474` — verify the new
  catch paths don't leave a stale error banner after a successful retry).

## Constraints

- No behavior change for well-formed events — the guards only reject
  non-Node values that would have thrown anyway.
- Do not delete or weaken existing tests.
- Keep files under the 500-line limit (AGENTS.md); `board-goal-dialog.js` is
  ~700 lines — if your edits push it further, prefer extracting a cohesive
  helper module over adding lines.
- Vanilla JS only, no build step, no new dependencies.

## Tests

- Unit tests (if the repo has a JS test harness; otherwise Python-side tests
  that exercise the server payloads that produced the bad shape):
  - `h()` with a non-Node child does not throw and logs.
  - `appendPipelineEvent` / goal-dialog event append with a builder returning
    a non-node skips the append and logs.
- Manual verification note in the commit message: select a card whose
  pipeline was interrupted by a server restart (the scenario that triggered
  this) and confirm no DOMException banner and a console stack trace if any
  render path fails.

## Done when

- No `appendChild` of a builder-produced value can throw a DOMException.
- Every render-failure catch logs a full stack trace to the console with a
  context string.
- Full test suite green; commit with a concise message.
