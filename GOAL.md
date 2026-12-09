# Goal 03: Move the v2 loop under ralphman as ralphman/loop

RalphMan is becoming the primary source folder. The v2 loop
(`ralph2/`) moves under it as `ralphman/loop/`, housing loop concerns
only. After this goal there is no top-level `ralph2/` package; the
scheduler, board, and chat import the loop from its new home. The
registries stay in `tools/` — they are consumed by both the loop and
the chat and must not move.

Depends on goals 00, 01, and 02 (the loop must already import the
shared layer, so the move is purely mechanical).

## What to build

1. **Move the package:** `git mv ralph2 ralphman/loop`. Preserve
   history (use git mv, not copy+delete). Update `ralphman/loop/`
   module docstrings: it is the v2 loop, a loop-concerns-only package
   under RalphMan.

2. **Rewire imports** across the workspace:
   - `ralphman/scheduler_service.py`: `ralph2.engine`,
     `ralph2.progress_store`, `ralph2.sinks`, `ralph2.settings`,
     `ralph2.prompts` → `ralphman.loop.*` (or the in-package relative
     form used by sibling modules — match the existing ralphman import
     style).
   - `ralphman/board.py`: `ralph2.prompts.DEFAULT_PROMPT` → new home.
   - `ralphman/log_exporter.py`: `ralph2.settings` → new home.
   - `tools/verify_log_exporter.py`: `ralph2.engine`, `ralph2.sinks`,
     `ralph2.settings` → new home.
   - `run_tests.py` and any test discovery config: the loop's test
     suite now lives under `ralphman/loop/tests/` (or
     `ralphman/tests/loop/` — pick one and be consistent; prefer
     keeping the tests inside the moved package as
     `ralphman/loop/tests/`).
   - Internal relative imports inside the package (`from .engine
     import ...` etc.) need no change; fix any absolute `ralph2.`
     imports inside the package itself.

3. **Standalone entry point:** if `ralph2` had a `__main__`/CLI entry,
   preserve it at the new path (`python -m ralphman.loop` or the
   equivalent). If there was none, do not add one.

4. **No `ralph2` references remain** outside git history: grep the
   workspace for `ralph2` (code, configs, docs, test files) and update
   or remove. README.md mentions may be updated for accuracy.

## Acceptance criteria

- [ ] `ralph2/` no longer exists at the workspace root; the package
      lives at `ralphman/loop/` with git history preserved
      (`git log --follow` works on a moved file).
- [ ] `grep -rn "ralph2" --include=*.py .` (excluding `.git`,
      `__pycache__`, and historical docs) returns nothing.
- [ ] All suites pass: ralphman (including the moved loop tests),
      tools, tests/, and the verify script runs.
- [ ] `tools/` registries are untouched and still at `tools/`.
- [ ] `ralph/` untouched; `shared/` untouched.

## Additional information

- This goal is deliberately mechanical: no logic changes, no behaviour
  changes. If a test fails for a reason other than an import path,
  stop and diagnose rather than papering over it.
- The scheduler importing `ralphman.loop.engine.run_loop` is the
  legitimate loop-driver relationship; do not abstract it further.
- `shared/` and `tools/` stay at the workspace root: they are consumed
  by ralphman, the loop, and (for tools) the chat. Moving them under
  ralphman would invert the dependency direction.
