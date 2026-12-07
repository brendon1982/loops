# Progress

## End-of-iteration progress phase — implemented and verified

### What changed

- **`ralph.py` (loop level)**
  - New `--progress-steps` CLI flag (env `RALPH_PROGRESS_STEPS`, default 5),
    validated to be at least 1.
  - New `progress_message(steps)` builds the explicit end-of-iteration
    instruction telling the model to update PROGRESS.md within the given
    step budget.
  - `run_iteration` now reserves the last `progress_steps` turns of each
    iteration for a dedicated progress phase: when the work steps are
    exhausted it injects the instruction as a user message, logs a
    `progress_phase` JSONL event, and prints a console note.
  - The setting is recorded in the run `config.json`.
- **`ralphman/settings.py` (RalphMan level)**
  - New `progressSteps` setting (default 5), validated as an integer ≥ 1.
  - `build_ralph_args` flows it down as `--progress-steps`.
- **RalphMan UI**
  - `index.html`: new "Progress steps" number input.
  - `static/js/settings.js`: renders, collects, and client-side validates
    `progressSteps` (mirrors server rules).
- The feeder needed no change: it re-reads settings.json and passes the
  built flag list to `ralph.cmd` on every loop.

### Tests (all passing)

- `test_ralph.py` — new `ProgressPhaseTests`: instruction text names the
  step budget and PROGRESS.md; instruction injected exactly once at the
  phase boundary with correct step number; default constant; oversized
  progress_steps still instructs with a one-step minimum.
- `ralphman/tests/test_settings.py` — default value, integer validation,
  range check, `--progress-steps` flag in `build_ralph_args`.
- `ralphman/tests/settings.test.js` — form population, save payload, and
  client-side validation for `progressSteps`.

### Verification

- `python -m unittest test_ralph` — 17 tests OK
- `python -m unittest ralphman.tests.test_settings test_ralph_feeder` — 29 tests OK
- `python -m unittest tools.test_tools tools.test_intent` — 55 tests OK
- `node ralphman/tests/run-all.js` — 6/6 files passed (13 settings tests)
- CLI sanity: `--progress-steps 7` parses; feeder flags include
  `--progress-steps 5` by default.