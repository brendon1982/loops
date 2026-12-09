# Goal 04: Freeze v1 — make ralph/ a true island

The v1 loop (`ralph/`) is the frozen disaster-recovery loop: nothing
should reference it and it should reference nothing. Goals 00–03 cut
every inbound reference (the chat moved to the shared layer, the loop
moved under ralphman). This goal verifies the isolation, enforces it
with a guard test, and documents the freeze.

Depends on goals 00, 01, 02, and 03.

## What to build

1. **Verify isolation:** grep the workspace for `import ralph\b`,
   `from ralph import`, and `from ralph.` (excluding `ralph2`/
   `ralphman`/`ralph_feeder` matches and `ralph/` itself). Fix any
   stragglers found.

2. **Guard test:** add a test (e.g. `tests/test_v1_island.py`) that
   scans all non-`ralph/` Python source in the workspace for imports
   of the `ralph` package and fails if any are found. Allowlist:
   nothing — the scan should be absolute. The test must also assert
   the reverse direction: no module inside `ralph/` imports
   `shared`, `tools`, `ralphman`, or the loop package (v1 keeps its
   own copies of everything).

3. **Documentation:** update README.md (and PROGRESS.md notes) to
   state that `ralph/` is the frozen disaster-recovery loop: it is
   self-contained, imports nothing shared, and is referenced by
   nothing. Future changes go to the loop under `ralphman/loop/`.

4. **Do not modify `ralph/` itself.** The freeze means v1 stays
   byte-identical; if the guard test finds a violation inside `ralph/`
   (e.g. a stray shared import), fix the *other* side or document the
   exception — never edit v1 to pass the test.

## Acceptance criteria

- [ ] The guard test passes: no module outside `ralph/` imports it,
      and nothing inside `ralph/` imports `shared/`, `tools/`,
      `ralphman/`, or the loop package.
- [ ] `git status ralph/` is clean (v1 byte-identical to before this
      goal).
- [ ] v1's own tests pass untouched.
- [ ] README.md documents the freeze.
- [ ] Full test suite passes.

## Additional information

- `ralph_feeder.py` imports `ralphman.settings` (not `ralph`), so it
  is unaffected; verify rather than assume.
- The guard test is the enforcement mechanism for the architecture
  rule established across goals 00–03: v1 island, shared neutral
  layer, loop under ralphman, registries in tools/.
- After this goal the architecture is complete: chat and loop each
  have their own registry in `tools/`, the shared API client is the
  only meeting point, and v1 stands alone for disaster recovery.
