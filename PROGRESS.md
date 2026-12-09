# PROGRESS.md

## Goal 0: Decouple ralph2 from the v1 `ralph/` package — DONE (pending commit)

### What was done

1. **Vendored shared logic into `ralph2/`** (copies, `ralph/` untouched):
   - `ralph2/constants.py` — byte-identical copy of `ralph/constants.py`.
   - `ralph2/normalization.py` — byte-identical copy of `ralph/normalization.py`
     (its `from .constants import DURATION_LINE_RE` now resolves to
     `ralph2.constants`).
   - `ralph2/duplicates.py` — byte-identical copy of `ralph/duplicates.py`
     (still imports `tools.intent.operation_key`; `tools/` stays shared).
   - `ralph2/api.py` — vendored `api_request` + `chat` from `ralph/api.py`
     (same OpenAI-compatible behaviour; `resolve_model` not needed by v2).
2. **New v2-owned modules:**
   - `ralph2/prompts.py` — `DEFAULT_PROMPT`, `progress_message`,
     `reflection_message` copied from `ralph/prompts.py` (chat-specific
     `chat_reflection_message` intentionally not copied — chat stays v1).
   - `ralph2/progress_notes.py` — `append_progress_section`, `fenced`,
     `append_stuck_note`, `append_blocked_note` copied from
     `ralph/progress_notes.py` (stderr prefix changed `[ralph]` ->
     `[ralph2]`; no test asserts on it).
   - `ralph2/context.py` — `read_text` + `build_system_prompt` copied from
     `ralph/context.py` (truncation marker text changed to
     "[truncated by ralph2]"; no test asserts on it). `append_jsonl` not
     copied (unused by v2).
3. **Import rewiring:**
   - `ralph2/engine.py`: all six `ralph.*` imports replaced with relative
     `.constants/.context/.duplicates/.normalization/.progress_notes/.prompts`;
     `_default_chat` now imports from `.api`. Docstring updated: the
     "fixes benefit both loops" reuse claim replaced with the deliberate
     duplication rationale (v1 is a frozen disaster-recovery loop).
   - `ralph2/settings.py`: constants import changed to `.constants`.
4. **`ralph/` untouched:** `git diff --stat -- ralph/` is empty.

### Verification (all run this iteration)

- `grep -rn "from ralph\.\|import ralph\b" ralph2/ --include=*.py` -> no matches.
- `python -m unittest discover -s ralph2` -> 21 tests OK.
- `python -m ralph --help` -> OK.
- `python run_tests.py --python-only` -> all suites PASS (tests, feeder,
  tools, ralphman; 401 tests).
- `ralphman/log_exporter.py` does not import `ralph.constants` (it reads
  thresholds from the board DB); nothing to change there.

### Notes for next iterations

- Pre-existing uncommitted changes in the workspace (not made by this
  goal): `GOAL.md` modified, `goals/00-decouple-ralph2-from-v1.md`
  deleted, `PROGRESS.md` emptied — the goal was moved into `GOAL.md`.
- Goal A rewrites `ralph2/prompts.py` + `ralph2/context.py`; Goal C
  replaces `ralph2/progress_notes.py` with the SQLite store.
