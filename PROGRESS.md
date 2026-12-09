# Progress

## Iteration (Goal 00: shared layer)

### Accomplished
- Created the new `shared/` package at the workspace root:
  - `shared/__init__.py` — docstring states the dependency rule (no
    imports from `ralph/`, `ralph2/`, `ralphman/`, or `tools/` registries).
  - `shared/api_client.py` — seeded from `ralph2/api.py`: `api_request`
    (4 attempts, retry on 429/500/502/503/504 and network errors),
    `resolve_model` ported from `ralph/api.py` (keeps `SystemExit` when no
    models are returned), registry-neutral `chat()` with a required `tools`
    parameter, and the `DEFAULT_MAX_TOKENS` / `DEFAULT_TEMPERATURE` /
    `DEFAULT_TOOL_CHOICE` constants with their explanatory comments. No
    registry or `ralph*` imports.
  - `shared/constants.py`, `shared/normalization.py`, `shared/duplicates.py`,
    `shared/prompts.py` — copies of the `ralph2/` modules with docstrings
    updated to say they are the shared canonical versions; content otherwise
    identical.
  - `shared/tests/` — `test_api_client.py` (retry/backoff against a fake
    transport: success, retryable/non-retryable HTTP codes, network errors,
    exhaustion, backoff sleeps; `resolve_model` requested-wins / first-model
    / SystemExit; `chat()` sends the caller's tool list verbatim and returns
    the message dict; `tools` argument required; AST-based check that
    `api_client.py` imports no registry or `ralph*`/`tools` package) and
    `test_shared_helpers.py` (spot-checks that the shared helper modules
    behave identically to their `ralph2/` counterparts).
- `ralph/` and `ralph2/` untouched; nothing deleted.

### Verification so far
- `python -m unittest discover -s shared/tests -t . -p "test_*.py"` —
  28 tests, all pass (OK).
- One test fix during the run: cross-module dataclass `==` is always False,
  so the duplicates comparison now compares fields; the registry-neutrality
  check now uses the AST instead of a raw text search (docstrings mention
  the provenance).

### Final verification
- `python -m unittest discover -s shared/tests -t . -p "test_*.py"` —
  28 tests, all pass (OK).
- `python run_tests.py --python-only` — all suites PASS (tests, feeder,
  tools, ralphman; total 127.67s).
- `git status` shows no changes under `ralph/` or `ralph2/`; the only
  new tree is `shared/` (plus feeder-managed `GOAL.md`/`goals/`).
- `shared/api_client.py` imports only stdlib modules (`json`, `socket`,
  `time`, `urllib.error`, `urllib.request`) — no registry or `ralph*`
  imports.

### Status
- Goal 00 complete; committed.
