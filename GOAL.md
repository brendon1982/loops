# Goal 20: Fix _default_chat signature mismatch in the loop engine

Every goal loop dies instantly with:

```
TypeError: _default_chat() missing 1 required positional argument: 'settings'
```

The loop engine's default chat callable and its call site disagree on
the signature, so no goal can ever run.

## Context — the bug

In `ralphman/loop/engine.py`:

- Line ~120: `def _default_chat(messages: list[dict], settings: Settings) -> dict`
  — takes two parameters.
- Line ~448 (inside `_run_iteration`): `message = chat(messages)`
  — passes only the message list.
- Line ~216: when the caller passes no `chat`, `chat = _default_chat`.

The production path (`ralphman/scheduler_service.py::_run_card_loop`)
does not inject a `chat` callable, so every scheduler-run goal hits the
default and crashes on the first model call of iteration 1. The
scheduler then moves the card `todo -> wip -> failed` with the TypeError
as the error. Observed on 2026-12-10: both goals of the "Hello world
file feature" failed this way.

The `run_loop` docstring (~line 190) describes `chat` as "a callable
taking the message list and settings" — the call site contradicts the
documented contract.

## What to fix

Pick the simplest consistent contract and apply it everywhere:

1. **Decide the contract**: either
   - `chat(messages)` — settings captured by the default (e.g.
     `_default_chat` becomes a closure/factory bound to settings, or
     the settings are read from the run state), or
   - `chat(messages, settings)` — the call site passes settings.

   The closure/factory approach is preferred if it keeps the injected
   `chat` parameter simple for tests (a fake chat taking just the
   message list).

2. **Update the call site** in `_run_iteration` to match.

3. **Update the `run_loop` docstring** to describe the chosen contract
   accurately.

4. **Check the agent runner** (`ralphman/agent/runner.py`): it has its
   own `_default_chat(messages, settings)` (~line 90) and a similar
   injection point (~line 166). Verify its call site matches its
   contract too — fix it the same way if it has the same mismatch.

5. **Check all injected `chat` callables** (tests, any other caller of
   `run_loop`/the agent runner) and align them with the chosen
   contract.

## Constraints

- No behaviour changes beyond the fix: the loop must still call the
  model once per iteration with the message list (and settings if the
  chosen contract includes them).
- Stdlib only; no new dependencies.
- Do not change the `chat` injection parameter's existence — tests
  rely on injecting fakes.

## Tests

- A regression test: run `run_loop` with no injected `chat` (default
  path) against a stubbed `ralphman.loop.api.chat` (monkeypatch) and
  assert the loop reaches the model call without TypeError (e.g. the
  fake returns a completion and the loop proceeds to a tool call or
  promise).
- If the agent runner had the same mismatch, an equivalent test for
  the runner's default path.
- The full test suite must pass (`run_tests.py`).

## Acceptance criteria

- [ ] `run_loop` with the default chat callable no longer raises
      TypeError; the model call succeeds (verified by test).
- [ ] The `chat` contract is consistent between the docstring, the
      default, the call site, and all injected fakes.
- [ ] The agent runner's default chat path is verified (fixed if it
      had the same bug).
- [ ] Full test suite passes.