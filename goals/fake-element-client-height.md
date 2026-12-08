# Goal

Define `clientHeight` on the JS test harness's `FakeElement` so missing
scroll setup fails loudly instead of silently.

## Problem

`FakeElement` in `ralphman/tests/harness.js` defines `scrollTop` and
`scrollHeight` in its constructor but not `clientHeight`. Any code path
hitting a bottom-distance check (e.g. `isAtBottom()` in
`ralphman/static/js/chat.js`, or the equivalent in `feeder.js`) without the
test explicitly setting `clientHeight` computes
`scrollHeight - scrollTop - undefined` → `NaN <= 40` → `false`, so the
"at the bottom" branch is silently skipped and tests can pass for the
wrong reason.

## Fix

Add `this.clientHeight = 0;` next to `scrollTop` / `scrollHeight` in the
`FakeElement` constructor in `ralphman/tests/harness.js`.

## Acceptance criteria

- `FakeElement` defines `clientHeight` alongside `scrollTop` /
  `scrollHeight`.
- The full JS test suite passes.
