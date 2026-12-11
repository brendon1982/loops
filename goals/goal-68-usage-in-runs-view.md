# Goal 68: Show token usage in the Runs view and pipeline step lines

Depends on goals 63, 64, and 65 (model_message events carry usage;
iterations table records per-iteration totals; pipeline steps record
real token totals).

With usage flowing through every sink, surface it where loop and
pipeline runs are inspected.

## What to build

1. **Runs view — per-iteration tokens** (`ralphman/static/js/runs.js`):
   the iteration list already renders status/steps per iteration; add
   the iteration's token total from the `iterations` row (goal 64's
   data, already exposed by the board API's iteration rows) — e.g.
   "iter 2 · complete · 14 steps · 48.2k tokens". Hide the tokens
   part when the value is NULL (older runs).

2. **Runs view — per-message usage on assistant events**: the event
   bubbles render `model_message`/`assistant` events; when the event
   carries `usage`, show a small line (e.g. "↑ 12.4k / ↓ 512 tokens")
   on the bubble. Hidden when usage is None. Keep it inside the
   existing bubble chrome — no new event kinds.

3. **Pipeline step lines**: these already render a tokens slot (fed by
   goal 65's fix); verify the label reads correctly now that the value
   is real tokens, and format large numbers compactly (k) consistent
   with the chat meter (goal 49).

4. **Tests** (`runs.test.js`, `board-pipeline.test.js`):
   - iteration line shows tokens when present, hides when NULL;
   - assistant bubble shows usage when present, hides when None;
   - pipeline step line formats the real token total.

## Constraints

- Presentation only: no changes to APIs, sinks, or event contracts —
  read what goals 63–65 already expose.
- Follow the existing runs.js rendering patterns and the test
  harness; extend the harness only if it lacks a needed behaviour,
  minimally and in its existing style.
- Full test suite must pass (`python run_tests.py`).

## Definition of done

- Loop runs show per-iteration and per-message token usage; pipeline
  step lines show real token totals; everything degrades cleanly for
  runs recorded before usage existed.