# Goal: Split tools/board_insight.py and tools/intent.py

Two tools files just over the limit:
- `tools/board_insight.py` — 528 lines.
- `tools/intent.py` — 525 lines.

Split each so no file exceeds ~500 lines.

## Steps

1. Read both files; identify the natural seams in each (e.g. insight
   computation vs. formatting vs. tool registration in
   `board_insight.py`; intent parsing vs. matching vs. tool wiring in
   `intent.py` — adjust to what's actually there).
2. Check how `tools/core.py` was split (see the `tools/core/` package)
   and follow the same conventions.
3. Split each into sibling modules (or a package), keeping the public
   entry points used by the dispatcher unchanged (re-export if you use
   a package).
4. Update imports across `tools/`.
5. Run `tools/test_intent.py` and any board-insight tests, plus the
   full suite; all must pass.
6. Remove `tools/board_insight.py` and `tools/intent.py` from the
   ALLOWLIST in `tests/test_file_size_guardrail.py`.
7. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- Pure refactor: no behavior or API changes.
- No new module over 500 lines.