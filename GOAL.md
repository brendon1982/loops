# Goal 19: Rename board tools to the goal vocabulary (full vertical)

The feature-level redesign (goals 10–16) reframed the board: features
are the top-level unit and move between columns; what the board tools
still call "cards" are **goals**. The tool names and documentation were
never updated, so the chat bot (and users reading the tool list) see
"cards" everywhere and miss the feature/goal hierarchy entirely.

This goal renames the eleven card-scoped board tools to the goal
vocabulary **completely through the entire vertical** — spec names,
Python function names, module file names, constants, dispatch,
labels, intent signatures, prompts, and tests. No behaviour changes.
No inconsistencies: after this goal, no production code path or
model-visible string may still call a card-scoped tool a "board" tool
or a "card".

Depends on: goals 10–16 (features schema, API, coordinator, UI).

## Context — the settled vocabulary

From `investigations/feature-level-work-and-review-pipeline.md`:

- **Feature** — the unit of work; a container of goals; has a lifecycle
  status (`draft/running/reviewing/complete/attention`); moves between
  board columns.
- **Goal (card)** — the unit the scheduler runs; one goal = one loop
  run = one goal DB. Goals keep a `column` (`backlog/todo/wip/done/
  failed`) but do NOT have a status field; most column transitions are
  scheduler-driven. The UI renders goals nested inside feature cards.

## What to rename

The eleven card-scoped tools (model-visible name):

| Current | New |
|---|---|
| `board_list` | `goal_list` |
| `board_read` | `goal_read` |
| `board_create` | `goal_create` |
| `board_update` | `goal_update` |
| `board_delete` | `goal_delete` |
| `board_move` | `goal_move` |
| `board_tag` | `goal_tag` |
| `board_link` | `goal_link` |
| `board_comment` | `goal_comment` |
| `board_watch` | `goal_watch` |
| `board_events` | `goal_events` |

Keep the `board_` prefix (board-wide scope, not card-scoped):
`board_search`, `board_query`, `board_history`, `board_stats`.
Feature tools keep their names: `feature_create/list/read/update/delete`.

Parameter renames: `card_id` → `goal_id` in the renamed tools' specs,
dispatch signatures, and every caller.

## The full vertical (every layer must change together)

1. **Tool specs** (`tools/board_tools.py`, `tools/board_comment.py`,
   `tools/board_link.py`, `tools/board_tag.py`, `tools/board_watch.py`,
   `tools/board_insight.py`): `TOOL_NAME_*` constants, spec `name`
   fields, parameter names/descriptions.

2. **Python function names**: `board_list()` → `goal_list()`, etc.
   (the eleven functions above; `board_history`, `board_stats`,
   `board_query`, `board_search` keep their names).

3. **Module file names** — rename the card-scoped tool modules:
   - `tools/board_tools.py` → `tools/goal_tools.py`
   - `tools/board_comment.py` → `tools/goal_comment.py`
   - `tools/board_link.py` → `tools/goal_link.py`
   - `tools/board_tag.py` → `tools/goal_tag.py`
   - `tools/board_watch.py` → `tools/goal_watch.py`
   - `tools/board_insight.py` stays (it holds `board_history`,
     `board_stats`, and `board_events`; move `board_events` →
     `goal_events` function within it, or split it out — pick the
     simplest and note the choice in PROGRESS.md).
   - `tools/board_support.py`, `tools/board_query.py`,
     `tools/board_search.py` keep their names (board-wide scope).

4. **Spec list constants**: `BOARD_CORE_TOOL_SPECS` →
   `GOAL_CORE_TOOL_SPECS`, `BOARD_COMMENT_TOOL_SPECS` →
   `GOAL_COMMENT_TOOL_SPECS`, and likewise for link/tag/watch. Update
   the imports and the `TOOLS` assembly in `tools/chat_registry.py`.

5. **Dispatch and routing** (`tools/core.py`):
   - `BOARD_TOOLS` frozenset: replace the eleven renamed entries with
     their `goal_*` names; keep `board_history`, `board_stats`,
     `board_query`, `board_search`. Consider renaming the constant to
     reflect the mixed set (e.g. `BOARD_TOOLS` stays as the name for
     "board-registry tools" — decide and be consistent).
   - `BOARD_CARD_TOOLS` → `GOAL_CARD_TOOLS` (per-goal intent
     signatures `goal:<goal_id>`).
   - All dispatch branches and imports.
   - `_board_label()` / `make_tool_metadata()` labelling: labels for
     the renamed tools must say "goal" (e.g. `goal_move <goal_id> ->
     todo`), and read `goal_id` from arguments.
   - The module docstring's tool-name list.

6. **Intent signatures** (`tools/intent.py`): docstring tool list,
   per-card signature lists (`board:<card_id>` → `goal:<goal_id>`),
   and any keyword lists referencing the old names.

7. **Chat system prompt** (`ralphman/chat_engine.py`): the tool list
   in the prompt text.

8. **Tests**: rename every reference in `tools/test_board_tools.py`,
   `test_board_comment.py`, `test_board_link.py`, `test_board_tag.py`,
   `test_board_watch.py`, `test_board_insight.py`, `test_intent.py`,
   `test_tools.py`, and any other file referencing the old names
   (grep for each old name to be sure). Rename the test modules that
   mirror renamed modules (e.g. `test_board_tools.py` →
   `test_goal_tools.py`).

9. **Docs in-repo**: `tools/core.py` and `tools/intent.py` docstrings
   (covered above). `investigations/*.md` are a historical record —
   leave them as-is. `ralphman/README.md` and the root `README.md`:
   update any tool-name lists if present (grep first).

## Documentation rules (settled with the user)

1. **No database mentions.** The storage layer is transparent to the
   agent. Remove "and its goal database", "from its goal database
   (SQLite is the source of truth)", etc. Column/status vocabulary may
   stay where it describes what comes back.
2. **Say "goal", not "card"**, in the renamed tools' descriptions.
3. **`goal_move`** must reflect reality: goals rarely move manually —
   the scheduler drives todo→wip→done/failed. Mention the
   failure-recovery use case (move a failed goal back to todo to
   retry).
4. **`goal_create`** must explain decomposition: pass `feature_id` to
   make the goal a child of an existing feature; goals without a
   `feature_id` are plain board cards and always eligible.
5. **`board_query`** description: describe available data ("the board
   catalogue: features, goals, history" / "a goal's data: goal,
   iterations, events"), not database files.
6. **Feature tool docs**: replace "goal cards" with "goals"; fix the
   `feature_create` cross-reference to `goal_create(feature_id=...)`.

## Suggested descriptions (starting point — polish as needed)

- `goal_list`: "List goals, grouped by column in board order. Goals
  are the children of features (see feature_list for the feature-level
  view). Optionally filter by column, a case-insensitive title
  substring, and/or a tag, and cap the number of goals returned.
  Feature titles/descriptions are searchable via board_search (FTS5)."
- `goal_read`: "Read one goal in full: its record, its goal text
  (title/body/prompt), its parent feature, and its most recent history
  rows. Identify the goal by goal_id, or by a unique title."
- `goal_create`: "Create a goal. Goals in the todo column are queued
  for the scheduler immediately; backlog goals wait. Pass feature_id
  to make the goal a child of an existing feature — this is how you
  decompose a feature into goals. Goals without a feature_id are plain
  board cards and are always eligible for scheduling."
- `goal_update`: "Edit a goal's title, description, or goal text. Only
  goals in the backlog column are editable."
- `goal_delete`: "Delete a goal. The goal's movement history rows
  survive (the log is append-only). Note: deleting a feature cascades
  to its non-done goals — use feature_delete for that."
- `goal_move`: "Move a goal to another column (e.g. move a failed goal
  back to todo to retry it), or reorder it within its current column.
  Most goal transitions (todo → wip → done/failed) are driven by the
  scheduler automatically. The movement is recorded in the goal
  history with reason 'user'."
- `goal_tag`: "Manage the tags of one goal. Provide 'add' and/or
  'remove' (comma-separated tag names) to change the tags, or neither
  to list the goal's current tags. Tag names are normalised (trimmed,
  lowercased) and created on demand. Returns the goal's tag list after
  the operation."
- `goal_link`: "Manage the links (relations) of one goal. Provide
  'link_to' and 'kind' (depends_on, related_to, or blocks) to add a
  directed link from this goal to another goal; provide 'remove' (with
  'link_to' to remove that link, or without to remove all links of
  'kind' in either direction) to remove links; or neither to list the
  goal's current links. depends_on/blocks links that would create a
  cycle are refused. Returns the goal's link list after the
  operation."
- `goal_comment`: "Manage the comments (annotations) of one goal.
  Provide 'add' (the comment text, with optional 'author', default
  'assistant') to append a comment, or neither to list the goal's
  current comments. Comments are append-only and may be added to goals
  in any column. Returns the goal's comment list after the operation."
- `goal_watch`: "Block until one goal reaches a terminal state and
  return the outcome. 'until' selects the target: 'done', 'failed', or
  'any' (default; the goal leaves 'wip', i.e. reaches done or failed).
  'timeout_s' caps the wait (default 300, maximum 1800); on timeout
  the goal's current state is returned with a 'timed_out: true'
  marker. A goal already in the target state returns immediately.
  Returns the final goal record (column, exit_status, error,
  started_at, finished_at) plus the goal's most recent history rows."
- `goal_events`: "Read a goal's loop event stream. Events are returned
  in seq order with seq, iteration, kind, step, payload (parsed JSON
  when valid, raw text otherwise), and created timestamp. Optionally
  filter by iteration, kind, and/or a seq high-water mark (after)."

## Constraints

- No behaviour changes: same parameters (modulo the `card_id` →
  `goal_id` rename), same return shapes, same storage.
- Board tools stay chat-registry only; loops never see them.
- Do not rename `board_search`, `board_query`, `board_history`,
  `board_stats`, or the `feature_*` tools.
- No aliases for the old names: the rename is clean, not additive.
  (The board is not yet in use — there is no compatibility burden.)
- Stdlib only; no new dependencies.

## Tests

- Update every existing test that references the old names; the full
  suite must pass (`run_tests.py`).
- Add/extend a dispatch test asserting the new names resolve and the
  old names do not.
- Assert the renamed specs' descriptions contain no "database"
  mentions and use "goal" vocabulary (a simple spec-text test is
  fine).
- Grep check: after the change, `grep -rn "board_list\|board_read\|board_create\|board_update\|board_delete\|board_move\|board_tag\|board_link\|board_comment\|board_watch\|board_events" tools/ ralphman/` returns nothing outside
  `investigations/` and comments that deliberately record the rename.

## Acceptance criteria

- [ ] The eleven tools are registered under their `goal_*` names with
      `goal_id` parameters; specs, functions, modules, constants,
      dispatch, labels, intent signatures, and the chat prompt are all
      updated — no layer still references the old names.
- [ ] Descriptions follow the documentation rules above (no database
      mentions; goal vocabulary; failure-recovery note on goal_move;
      decomposition note on goal_create).
- [ ] `board_search`, `board_query`, `board_history`, `board_stats`,
      and the `feature_*` tools keep their names (docs tweaked per the
      rules where applicable).
- [ ] No aliases for old names; old names do not resolve.
- [ ] Full test suite passes.