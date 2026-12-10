# Progress

## Iteration 1 — full reconnaissance (no code changes yet)

Explored every layer the rename touches. No files modified; workspace is
clean except GOAL.md/PROGRESS.md.

### Key findings (verified by reading/grep)

- **Modules to rename**: `tools/board_tools.py` → `goal_tools.py`,
  `board_comment.py` → `goal_comment.py`, `board_link.py` → `goal_link.py`,
  `board_tag.py` → `goal_tag.py`, `board_watch.py` → `goal_watch.py`.
  `board_insight.py` stays; `board_events` → `goal_events` function inside
  it (simplest option — it shares `_fmt_payload`/helpers with the module).
- **Constants**: `BOARD_CORE_TOOL_SPECS` → `GOAL_CORE_TOOL_SPECS`,
  `BOARD_COMMENT/LINK/TAG/WATCH_TOOL_SPECS` → `GOAL_*_TOOL_SPECS`.
  `BOARD_INSIGHT_TOOL_SPECS` stays (module keeps history/stats).
- **core.py**: `BOARD_TOOLS` frozenset — keep the name (it means
  "board-registry tools", mixed set); replace the 11 entries with
  `goal_*` names. `BOARD_CARD_TOOLS` → `GOAL_CARD_TOOLS`. `_board_label()`
  must read `goal_id` and say "goal". Dispatch table `_BOARD_CORE_DISPATCH`
  keys + lambdas renamed; `board_watch` special branch → `goal_watch`
  (reads `goal_id`). Module docstring tool list updated.
- **intent.py**: `board_intent()` currently routes on `name.startswith("board_")`
  in `intent_signature()`/`operation_key()` — must also route `goal_*`
  names. `_BOARD_CARD_TOOLS` → `GOAL_CARD_TOOLS` with `goal_*` names;
  per-goal signature `goal:<goal_id>`; listing signature stays
  `board:list:<filter>` (board-wide vocabulary) — decide and keep tests
  in sync. Docstring updated.
- **chat_registry.py / loop_registry.py**: import lists + docstrings.
- **chat_engine.py**: `CHAT_SYSTEM_PROMPT` tool list (lines 26–29).
- **feature_tools.py**: "goal cards" → "goals" in descriptions/docstrings;
  `feature_create` cross-ref `board_create(feature_id=...)` →
  `goal_create(feature_id=...)`.
- **board_query.py / board_search.py**: keep names; tweak `board_query`
  description per doc rule 5 (no database-file mentions; describe data).
  `board_search` description says "cards" — tweak to goal vocabulary.
- **board_support.py / db_template.py**: docstrings mention old tool
  names — update.
- **Tests to rename**: `test_board_tools.py` → `test_goal_tools.py`,
  `test_board_comment.py` → `test_goal_comment.py`, `test_board_link.py`
  → `test_goal_link.py`, `test_board_tag.py` → `test_goal_tag.py`,
  `test_board_watch.py` → `test_goal_watch.py`. `test_board_insight.py`
  stays (rename `board_events` refs → `goal_events`). Also update
  `test_intent.py`, `test_tools.py`, `test_feature_tools.py`,
  `test_board_query.py` (comment), `ralphman/tests/test_chat_engine.py`
  (prompt test + TOOLS names), `ralphman/agent/tests/test_runner.py`
  (uses `"board_list"` as an unknown-tool name — can stay or switch to
  any unknown name; switch to `goal_list` for consistency).
- **NOT to rename**: `ralphman/board_api.py::handle_board_delete` and
  `ralphman/server.py` route — that's the HTTP API handler for
  `DELETE /api/board/cards/...`, not the chat tool. Leave as-is.
  `ralphman/tests/test_coordinator.py` `board_events` is a local variable
  (drained queue) — leave as-is.
- **Result strings**: tool outputs say "card"/"card_id" (e.g. "created
  card:", "moved card", "card %s: no comments"). No behaviour changes
  allowed, but these are model-visible strings — the goal says no
  model-visible string may call a card-scoped tool a "card". Renaming
  result strings is a judgement call: safest is to rename user-facing
  labels ("card:" → "goal:", "card_id" → "goal_id" in error messages)
  and update the tests that assert them. This is a larger surface; do it
  carefully file by file.
- `run_tests.py` discovers `tools/test_*.py` by pattern — renamed test
  modules are picked up automatically.

### Next step (iteration 2)

Start the mechanical rename, module by module, in this order:
1. `git mv` the five modules + five test modules.
2. Rewrite `tools/goal_tools.py` (constants, specs with new descriptions
   from GOAL.md, function names, `goal_id` params, result strings).
3. Same for goal_comment/goal_link/goal_tag/goal_watch.
4. `board_insight.py`: rename `board_events` → `goal_events` (spec +
   function + `goal_id` param).
5. Update `core.py`, `intent.py`, `chat_registry.py`, `loop_registry.py`,
   `chat_engine.py`, `feature_tools.py`, `board_query.py`,
   `board_search.py`, `board_support.py`, `db_template.py` docstrings.
6. Update all test files; add dispatch test (new names resolve, old
   names don't) and spec-text test (no "database", goal vocabulary).
7. Run `python run_tests.py --python-only`; then the grep check from
   GOAL.md.

## Iteration 2 — production-code rename complete; tests still pending

### Done this iteration (all verified: `python -c "import tools.chat_registry,
tools.loop_registry, tools.core, tools.intent"` succeeds)

1. **`git mv`** done for the five modules and five test modules
   (`goal_tools.py`, `goal_comment.py`, `goal_link.py`, `goal_tag.py`,
   `goal_watch.py` + matching `test_goal_*.py`).
2. **`tools/goal_tools.py`** fully rewritten: `TOOL_NAME_*` constants and
   spec names are `goal_*`; `GOAL_CORE_TOOL_SPECS`; functions
   `goal_list/goal_read/goal_create/goal_update/goal_delete/goal_move`
   with `goal_id` parameters; descriptions follow the GOAL.md doc rules
   (no database mentions, goal vocabulary, failure-recovery note on
   `goal_move`, decomposition note on `goal_create`). Result strings
   renamed: "created goal:", "updated goal:", "moved goal", "deleted
   goal", "goal:" record header, "goal:" goal-text header (kept the
   second "goal:" section header to avoid a "goal text:" label that
   could confuse; tests must assert "goal:"), error messages say
   `goal_id`/`no goal with title`/`matches N goals`/`only backlog goals
   are editable`.
3. **`tools/goal_comment.py`, `goal_link.py`, `goal_tag.py`,
   `goal_watch.py`** fully rewritten the same way: `goal_*` names,
   `goal_id` params, `GOAL_*_TOOL_SPECS` constants, goal-vocabulary
   descriptions and result strings ("goal %s: no comments/links/tags",
   "goal %s reached %s", "cancelled: stopped waiting for goal %s",
   "timed_out: true (goal %s ...)"). `goal_watch` imports helpers from
   `tools.goal_tools`.
4. **`tools/board_insight.py`**: `board_events` → `goal_events` (spec
   name, function, `goal_id` param, "events for goal %s" output,
   "no goal database for goal %s" error); `board_history` keeps its
   name but its `card_id` param is now `goal_id` and output says
   "history for goal %s" / "(goal deleted)"; `board_stats` output
   strings say "goal(s)" ("board stats (%d goal(s))", "goals per
   column", "finished goals", "iterations per done goal", "goals
   started/finished ..."); `board_history` spec description uses
   goal vocabulary. Imports `COLUMNS, _fmt_time` from `tools.goal_tools`.
5. **`tools/core.py`**: imports updated; `BOARD_TOOLS` frozenset now
   holds the 11 `goal_*` names + `board_history/board_stats/board_query/
   board_search` (name kept — it means "board-registry tools");
   `BOARD_CARD_TOOLS` → `GOAL_CARD_TOOLS`; `_board_label()` reads
   `goal_id` and special-cases `goal_create`/`goal_move`;
   `_BOARD_CORE_DISPATCH` keys renamed (`goal_*`, plus `board_history`
   now passes `goal_id=`); the blocking branch is `goal_watch` reading
   `goal_id`; module docstring tool list updated.
6. **`tools/intent.py`**: `_BOARD_CARD_TOOLS` → `GOAL_CARD_TOOLS` with
   `goal_*` names (incl. `board_history`); per-goal signature is now
   `goal:<goal_id>` (was `board:<card_id>`); `intent_signature()` and
   `operation_key()` route `name.startswith("goal_")` too; docstring
   updated. Listing signature stays `board:list:<filter>`.
7. **`tools/chat_registry.py` / `tools/loop_registry.py`**: imports and
   docstrings updated to the new module/constant names.
8. **`ralphman/chat_engine.py`**: `CHAT_SYSTEM_PROMPT` lists the new
   `goal_*` names.
9. **`tools/feature_tools.py`**: "goal cards" → "goals" everywhere
   (descriptions, docstrings, output "goals:" header, "(no goals)",
   "non-done goals were deleted with it"); `feature_create`
   cross-reference now `goal_create(feature_id=...)`.
10. **`tools/board_query.py`**: description rewritten per doc rule 5
    ("the board catalogue: features, goals, history" / "a goal's data:
    goal, iterations, events"); `db` param description and `_resolve_db_path`
    use `goal:<goal_id>`; error strings say "no goal %s" / "no goal
    database for goal %s" / "db 'goal:' requires a goal id".
11. **`tools/board_search.py`**: description uses goal vocabulary;
    imports `COLUMNS` from `tools.goal_tools`; output header "search ok
    (%d goal(s)...)".
12. **`tools/board_support.py`**: docstring example names updated.

### Grep status

`grep -rn "board_list\|board_read\|board_create\|board_update\|board_delete\|board_move\|board_tag\|board_link\|board_comment\|board_watch\|board_events" tools/*.py`
outside test files returns only `_connect_board_readonly` in
`board_search.py` (a false positive — contains "board_read" as a
substring of "board_readonly"; harmless, but note the GOAL.md grep check
will flag it. Consider renaming that helper to `_connect_catalog_readonly`
or accepting the false positive with a comment).

### NOT yet done (next iteration)

1. **Test files** — the five renamed test modules (`test_goal_tools.py`,
   `test_goal_comment.py`, `test_goal_link.py`, `test_goal_tag.py`,
   `test_goal_watch.py`) still contain the OLD names/imports and will
   fail. Rewrite them: imports from `tools.goal_*`, function calls
   `goal_*`, `goal_id=` kwargs, dispatch names, and result-string
   assertions ("created goal:", "moved goal", "goal %s: no comments",
   "goal %s reached", "only backlog goals are editable", "no goal with
   title", "matches 2 goals", "goal_id or title is required", "deleted
   goal", "more goal(s) not shown", "board stats (N goal(s))", "goals
   per column", "finished goals", "iterations per done goal", "goals
   started (all time)", "history for goal", "(goal deleted)", "events
   for goal", "no goal database for goal", "search ok (N goal(s)",
   "goal:" record header in goal_read, "goals:" header in feature_read,
   "(no goals)" in feature_read).
2. **`tools/test_board_insight.py`** — rename `board_events` refs to
   `goal_events`, `card_id=` to `goal_id=`, and update the stats/history
   output assertions as above.
3. **`tools/test_intent.py`** — per-goal signature is now
   `goal:<goal_id>` (not `board:<card_id>`); update the board-intent
   tests accordingly (`goal_read` etc. → `goal:...`; listing tests for
   `goal_list`/`goal_create`/`goal_events` stay `board:list:...`).
4. **`tools/test_tools.py`** — registered-names lists (two places),
   metadata label tests (`goal_read abc123`, `goal_list wip`,
   `goal_create "..."`, `goal_move abc -> todo`), dispatch tests using
   `goal_list`/`goal_read`.
5. **`tools/test_feature_tools.py`** — "goal cards:" → "goals:",
   "(no goal cards)" → "(no goals)", `board_create` dispatch →
   `goal_create`, "created card:" → "created goal:".
6. **`tools/test_board_query.py`** — comment mentions `board_create`;
   also check `db="goal:<id>"` error-string assertions.
7. **`ralphman/tests/test_chat_engine.py`** — prompt test names and
   `assertIn("goal_list", names)` etc.
8. **`ralphman/agent/tests/test_runner.py`** — switch the unknown-tool
   name `"board_list"` to `"goal_list"` (or any unknown name).
9. **Add new tests** per GOAL.md: dispatch test asserting new names
   resolve and old names do not; spec-text test asserting renamed specs
   contain no "database" and use "goal" vocabulary.
10. **`tools/db_template.py`** docstring mentions `tools/test_board_*.py`
    — update to `tools/test_goal_*.py` (cosmetic).
11. Run `python run_tests.py --python-only`, then the GOAL.md grep check
    (decide on the `_connect_board_readonly` false positive).

## Iteration 3 — test rename complete; full suite passes

### Done this iteration

1. **Rewrote the five renamed test modules** (`test_goal_tools.py`,
   `test_goal_comment.py`, `test_goal_link.py`, `test_goal_tag.py`,
   `test_goal_watch.py`): imports from `tools.goal_*`, function calls
   `goal_*`, `goal_id=` kwargs, dispatch names, class names
   (`GoalToolTestCase` etc.), and result-string assertions ("created
   goal:", "moved goal", "goal %s: no comments/links/tags", "only
   backlog goals are editable", "no goal with title", "matches 2
   goals", "goal_id or title is required", "deleted goal", "3 more
   goal(s) not shown", "goal %s tags: urgent").
2. **`test_board_insight.py`**: `board_events` → `goal_events`,
   `card_id=` → `goal_id=`, stats/history output assertions updated
   ("board stats (N goal(s))", "goals per column", "finished goals",
   "iterations per done goal", "goals started/finished (all time)",
   "history for goal", "(goal deleted)", "events for goal").
3. **`test_intent.py`**: per-goal signature tests now use `goal_*`
   names and `goal:<goal_id>`; listing tests use `goal_list` /
   `goal_create` / `goal_events` with `board:list:...`.
4. **`test_tools.py`**: both registered-names lists updated to the
   `goal_*` names; metadata label tests (`goal_read abc123`,
   `goal_list wip`, `goal_create "..."`, `goal_move abc -> todo`);
   dispatch tests use `goal_list`/`goal_read`.
5. **`test_feature_tools.py`**: "goal cards:" → "goals:",
   "(no goal cards)" → "(no goals)", `BoardCreateFeatureTests` →
   `GoalCreateFeatureTests` dispatching `goal_create` with
   "created goal:".
6. **`test_board_query.py`**: comment `board_create` → `goal_create`;
   `test_nonexistent_goal_card_is_error` → `test_nonexistent_goal_is_error`
   asserting "no goal" (matches the new board_query error strings).
7. **`test_board_search.py` + `ralphman/tests/test_chat_engine.py`**:
   "card(s)" → "goal(s)" in search-output assertions (the production
   `board_search` output header changed in iteration 2).
8. **`ralphman/agent/tests/test_runner.py`**: unknown-tool name
   `board_list` → `goal_list`.
9. **`tools/db_template.py`** docstring: mentions `tools/test_goal_*.py`.
10. **New tests in `test_goal_tools.py`**:
    - `SpecTextTests`: all eleven `goal_*` spec names present; every
      description contains "goal" and no "database"/"sqlite"; no
      `card_id` parameter in any renamed spec.
    - `RegistryDispatchTests.test_old_board_names_do_not_resolve`:
      the six old core names return "error: unknown tool".

### Verification (actually run)

- `python run_tests.py --python-only` → **total PASS** (all modules,
  ~115s).
- GOAL.md grep check: `grep -rn "board_list|board_read|...|board_events"
  tools/ ralphman/ --include=*.py --include=*.md` returns only
  deliberate exceptions:
  - `tools/test_goal_tools.py` lines 392–393 — the new test asserting
    the old names do NOT resolve (deliberate record of the rename);
  - `test_empty_board_lists_all_statuses` / `test_empty_board_lists_all_columns`
    — false positives ("board_lists" substring in test method names);
  - `ralphman/board_api.py::handle_board_delete` + `server.py` route —
    HTTP API handler, not the chat tool (per iteration-1 decision);
  - `ralphman/tests/test_coordinator.py` `board_events` — local
    variable (drained queue), not the tool name;
  - `board_search.py::_connect_board_readonly` — false positive
    ("board_read" substring of "board_readonly"); left as-is.

## Iteration 4 — final verification and commit

1. Renamed `_connect_board_readonly` → `_connect_catalog_readonly` in
   `tools/board_search.py` (the last substring false positive in
   production code).
2. Re-verified acceptance criteria:
   - `ralphman/chat_engine.py` prompt lists the `goal_*` names ✓
   - `tools/core.py` docstring + imports + `BOARD_TOOLS`/`GOAL_CARD_TOOLS`
     updated ✓
   - `tools/intent.py` docstring, `GOAL_CARD_TOOLS`, `goal:<goal_id>`
     signatures, `goal_` routing ✓
   - No `card_id` in any renamed tool's spec/function signatures
     (remaining `card_id` hits are storage-layer column names in
     `board_insight.py`/`board_search.py` SQL — storage is transparent,
     per doc rule 1) ✓
   - "goal cards" hits are in internal docstrings of non-renamed
     modules (`propose_goal.py`, `board.py`, `coordinator.py`,
     `board_api.py`) — not model-visible tool descriptions; out of
     scope for the eleven renamed tools ✓
3. Grep check: only deliberate exceptions remain (test asserting old
   names don't resolve; `test_empty_board_lists_*` method-name false
   positives; `handle_board_delete` HTTP handler; `board_events` local
   variable in test_coordinator).
4. `python run_tests.py --python-only` → **total PASS** (run twice;
   one earlier run had two flaky timing failures in
   test_coordinator_api/test_shutdown_drain that passed on re-run —
   unrelated to this rename).
5. Committed all changes.
