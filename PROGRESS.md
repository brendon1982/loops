# Progress

## Iteration: refactor loop program into smaller files

- Split the 897-line `ralph.py` into a cohesive `ralph/` package:
  - `constants.py` — regexes, duplicate thresholds, defaults.
  - `prompts.py` — default system prompt, progress-phase and reflection messages.
  - `normalization.py` — tool-result and tool-call normalisation.
  - `duplicates.py` — `DuplicateState` and `command_key`.
  - `api.py` — `api_request`, `resolve_model`, `chat`.
  - `context.py` — `read_text`, `build_system_prompt`, `append_jsonl`.
  - `progress_notes.py` — PROGRESS.md section appends (stuck/blocked notes).
  - `iteration.py` — `IterationResult` and `run_iteration`.
  - `cli.py` — `parse_args`.
  - `main.py` — `main` and `detect_shell`; `__main__.py` for `python -m ralph`.
- `ralph/__init__.py` re-exports the full public surface, so `import ralph`
  and all existing tests work unchanged (zero test-file edits).
- `iteration.py` and `main.py` resolve `chat`/`execute_tool`/`resolve_model`/
  `run_iteration` through the package namespace so `mock.patch.object(ralph, ...)`
  in the tests still takes effect.
- Updated `ralph.cmd`/`ralph.sh` to `python -m ralph`; added `__main__.py`.
- README file table and references updated.

## Verification

- `python -m unittest discover -s tests` — 22 tests OK (unchanged test files).
- `python -m unittest discover -s tools` — 55 tests OK.
- `python -m unittest test_ralph_feeder` — 6 tests OK.
- `python -m ralph --help` works.

## Next step

- None; goal achieved. Commit the refactor.
