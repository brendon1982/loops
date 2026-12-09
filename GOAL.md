# Goal 0: Decouple the ralph2 loop from the v1 `ralph/` package (strict zero-touch)

The ralph2 engine (`ralph2/engine.py`) currently imports six modules from
the v1 `ralph/` package: `constants`, `context`, `duplicates`,
`normalization`, `progress_notes`, `prompts`, plus the model client in
`ralph/api.py`. The v1 loop is slated to become a disaster-recovery loop
(its own tool set, possibly a single `run_command` tool), and that
rework will be done *by the v2 loop itself* in a later goal. For that to
be safe, v2 must run with **zero imports from `ralph/`**, and the v1
package must not be modified by this goal — not one byte. If anything
breaks during the migration, the v1 loop must still run unchanged as the
recovery path.

## What to build

1. **Vendor the shared logic into `ralph2/`** (copy, do not move):
   - `ralph2/constants.py` — copy of `ralph/constants.py` (promise
     regexes, duplicate thresholds, default progress steps, default base
     URL). `ralph2/settings.py` and `ralph2/engine.py` import from here.
   - `ralph2/duplicates.py` — copy of `ralph/duplicates.py` (the
     duplicate-detection ladder: `DuplicateState`, `DuplicateThresholds`,
     `evaluate_call`, `command_key`, action constants).
   - `ralph2/normalization.py` — copy of `ralph/normalization.py`
     (`normalize_tool_calls`, `normalize_tool_result`).
   - The model client: replace the engine's `_default_chat` (which
     imports `ralph.api.chat`) with a v2-owned client. Either vendor the
     chat call into `ralph2/api.py` or inline it in the engine; keep the
     same OpenAI-compatible behaviour (base_url/api_key/model/max_tokens
     from `Settings`).

2. **Replace the v1-derived engine dependencies with v2-owned ones:**
   - `build_system_prompt` (from `ralph/context.py`): give `ralph2` its
     own system-prompt builder (e.g. `ralph2/context.py`). For this goal
     it may keep the same file-based behaviour (read `PROMPT.md`,
     `GOAL.md`, `PROGRESS.md` with the 20 KB cap) — later goals change
     the sources to SQLite/settings. The point is that v2 no longer
     imports v1's builder.
   - `progress_message` / `reflection_message` (from `ralph/prompts.py`):
     copy into a new `ralph2/prompts.py`. Content unchanged for this
     goal; later goals rewrite it for the SQLite progress store.
   - `append_stuck_note` / `append_blocked_note` (from
     `ralph/progress_notes.py`): copy into `ralph2/progress_notes.py`
     (or fold into the v2 prompts/notes module). Goal C replaces these
     with the SQLite store; this goal only removes the v1 import.

3. **Leave `ralph/` completely untouched.** No edits to any file under
   `ralph/`, including `ralph/__init__.py` re-exports. The v1 loop, its
   tests (`tests/`), and the chat engine's existing imports
   (`ralphman/chat_engine.py` imports `ralph.duplicates`,
   `ralph.normalization`, `ralph.prompts.chat_reflection_message`) keep
   working exactly as before. Do **not** move `chat_reflection_message`
   in this goal — chat stays as it is.

4. **Update `ralph2/engine.py` and `ralph2/settings.py` imports** to the
   new v2-owned modules. After this goal, `grep -rn "from ralph\.\|import
   ralph\b" ralph2/` must return nothing.

## Acceptance criteria

- [ ] `ralph2/` contains zero imports from the `ralph/` package
      (verified by grep and by the test suite passing).
- [ ] `git diff` shows **no changes under `ralph/`** — the v1 package is
      byte-identical after this goal.
- [ ] The v1 loop still runs: `python -m ralph --help` works and the v1
      test suite (`tests/`) passes unchanged.
- [ ] The ralph2 test suite (`ralph2/tests/`) passes unchanged — same
      event sequences, same statuses, same stuck/blocked behaviour
      (still file-based `PROGRESS.md` notes for now).
- [ ] The full test suite passes (`run_tests.py` / root suite).
- [ ] `ralphman/log_exporter.py` still works: it imports
      `ralph.constants` for the duplicate thresholds — that import may
      stay (it is not v2 code), or may be repointed at `ralph2.constants`
      if trivially safe; either is acceptable, but the exporter's
      behaviour must not change.

## Additional information

- This is a deliberate duplication: the engine docstring in
  `ralph2/engine.py` currently brags about reusing `ralph/` modules so
  "fixes benefit both loops". That trade is being reversed on purpose —
  v1 becomes a frozen disaster-recovery loop, so shared code would be a
  liability, not a benefit. Update the docstring to say so.
- The duplicated modules are small and pure (constants 16 lines,
  normalization 39, duplicates 118); the copy is mechanical. Do not
  "improve" the copies beyond what is needed to compile — behaviour must
  be identical, since the v2 tests assert on ladder behaviour.
- `tools/` is shared infrastructure, not v1 code: `tools/loop_registry.py`
  and `tools/core.py` may stay as they are for this goal. Goal C gives
  v2 its own tool list; do not change the registry here.
- Later goals build on this: Goal A rewrites `ralph2/prompts.py` and the
  v2 system-prompt builder; Goal B moves instructions to settings and the
  workspace DB; Goal C moves progress to SQLite. None of them will need
  to touch `ralph/` again.
