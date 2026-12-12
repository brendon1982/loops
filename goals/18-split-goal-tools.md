# Goal: Split tools/goal_tools.py

`tools/goal_tools.py` is 745 lines. Split it into focused modules so no
file exceeds ~500 lines.

## Steps

1. Read the file fully; inventory the tool definitions and helpers, and
   group by responsibility (e.g. goal CRUD tools, listing/query tools,
   links/tags/comments tools, shared schema/registration helpers —
   adjust to what's actually there).
2. Check how `tools/core.py` was split (see the `tools/core/` package)
   and follow the same conventions for registration/dispatch wiring.
3. Split into sibling modules under `tools/` (or a `tools/goal_tools/`
   package), keeping the public entry points used by the dispatcher
   unchanged (re-export if you use a package).
4. Update imports across `tools/`.
5. Run `tools/test_goal_tools.py` and any other tests importing it; all
   must pass.
6. Remove `tools/goal_tools.py` from the ALLOWLIST in
   `tests/test_file_size_guardrail.py`.
7. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- No new module over 500 lines.