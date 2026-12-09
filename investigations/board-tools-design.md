# Design: Board tools as first-class tool calls

Status: DRAFT v2 for iteration — 2026-12-09.
Supersedes v1 (CLI/HTTP/module mechanism question): the mechanism is
decided — **new modules under `tools/`, registered in `tools/registry.py`,
exposed as first-class tool calls** exactly like `run_command`/`read_file`.
Pick tools by number; we build the chosen set, then iterate.

## Context

Previously, chat sessions produced goal markdown files in `goals/` and the
feeder consumed them. The new scheduler draws exclusively from the Kanban
board in SQLite (`data/board.db` + per-card `data/goals/goal-<id>.db`).
We need a tool set that lets the assistant (and loop engines) interact
with the board with the same richness as the goals folder — plus take
advantage of what SQLite newly enables (queries, joins, history,
structured metadata).

## Mechanism (decided)

Each tool is a module in `tools/` following the existing conventions:

- `TOOL_NAME` + `TOOL_SPEC` (JSON-schema function spec) + a pure function
  returning a model-visible result string (errors as `error: ...` strings,
  never exceptions).
- Registered in the **chat registry** (`tools/chat_registry.py`): added
  to `TOOLS`, dispatched in `execute_tool()`, labelled in
  `tool_metadata()` (so duplicate detection and stuck notes name the
  real target, e.g. `board_create "Fix SSE dedupe"`).
- The registry is split (goal `12-registry-split.md`): chat and loops
  get separate registries sharing one core. **Board tools are registered
  in the chat registry only** — the loop registries
  (`ralph/`, `ralph2/`) do not see them.

### Integration notes (small, contained changes)

1. **Board path resolution.** `tools/` must not hard-code `ralphman/data/`.
   The tool functions take a `board_path` (defaulting to
   `<workspace>/ralphman/data/board.db`); `execute_tool` gains an optional
   `board_path` kwarg; `ralph2/engine.py` flows it from settings (the
   server already knows the data dir via `paths.DATA_DIR`). Tests pass a
   temp path.
2. **Store reuse.** Tools call `ralphman/board.py`'s `BoardStore`
   (imported defensively; on failure the tool returns a clear error string
   rather than crashing the loop). No new storage logic in `tools/`.
3. **Duplicate detection.** `tools/intent.py` gets signatures for the new
   tools (`board:<card_id>` for per-card ops, `board:list:<column>` for
   listing) so the warn/block ladder works on them too.

## Tool catalogue

### Group 1 — Core CRUD (goals-folder parity)

**1. `board_list`** — list cards.
- Args: `column` (filter), `search` (substring on title), `limit`.
- Output: cards grouped by column; id, title, position, workspace,
  instance, created/updated, exit_status.
- Parity with: `ls goals/`.

**2. `board_read`** — full detail for one card.
- Args: `card_id` (or `title` for unique-title lookup).
- Output: catalogue record + goal text (title/body/prompt from the goal
  DB) + last N history rows.
- Parity with: `read_file goals/<name>.md`.

**3. `board_create`** — create a card.
- Args: `title` (required), `description`, `goal_title`, `body`, `prompt`,
  `column` (default backlog; `todo` queues it immediately), `workspace`,
  `instance`, `position` (insert slot within column).
- Output: the created card record.
- Parity with: writing a new goal file. `BoardStore.create_card` already
  creates the goal DB eagerly.

**4. `board_update`** — edit an editable card.
- Args: `card_id`, any of `title`, `description`, `goal_title`, `body`,
  `prompt`.
- Rule: only backlog cards are editable (matches the UI's rule); refuse
  with a clear error otherwise.
- Parity with: rewriting a goal file before the feeder picks it up.

**5. `board_delete`** — delete a card and its goal DB.
- Args: `card_id`. History rows survive (append-only log).
- Parity with: `rm goals/<name>.md`.

**6. `board_move`** — move/reorder.
- Args: `card_id`, `column`, `position` (optional slot).
- This is the "queue it" action: `board_move <id> column=todo` puts a
  backlog card in the scheduler's queue. Reason recorded as `user`.
- Parity with: renaming/reordering goal files to control feeder order.

### Group 2 — Insight (read-only)

**7. `board_history`** — movement history.
- Args: `card_id` (one card, oldest first) or board-wide (newest first,
  `limit`/`offset`).
- Surfaces `card_history`: who moved what, why, exit status, error.
- New capability: the goals folder had no history at all.

**8. `board_events`** — read a card's loop event stream.
- Args: `card_id`, `iteration`, `kind` filter, `after` (seq), `limit`.
- Reads the goal DB `events` table (SQLite is source of truth; the
  `.ralph/` filesystem tree is a derived archive).
- New capability: structured, filterable access to what a loop actually
  did — richer than parsing jsonl files.

**9. `board_query`** — read-only SQL.
- Args: `db` (`board` or `goal:<card_id>`), `sql`.
- Enforces: single SELECT/WITH statement, read-only connection, row cap.
- The unlock SQLite gives us: "show me every card that failed twice",
  "average iterations per completed card", "cards idle in backlog > 7
  days". Guarded so it can never mutate state.

**10. `board_stats`** — canned aggregates.
- Args: `since_days` (optional).
- Output: counts per column, completion/failure rate, median iterations
  per done card, throughput over time, oldest backlog item age.
- New capability: the folder workflow had zero observability.

### Group 3 — SQLite-enabled enhancements (need small migrations)

**11. `board_search`** — full-text search.
- New migration: FTS5 virtual table over card title/description + goal
  body, kept in sync by triggers (or rebuilt on demand).
- Args: `query`, `column` filter.
- New capability: "find the card where we discussed the SSE dedupe bug".

**12. `board_tag`** — tags.
- New migration: `tags` + `card_tags` tables.
- Args: `card_id`, `add`, `remove`, `list`; plus `board_list` gaining a
  `tag` filter.
- New capability: orthogonal labelling (area, type, priority) without
  abusing columns or titles.

**13. `board_link`** — relations between cards.
- New migration: `card_links` (`from_id`, `to_id`, `kind`
  `depends_on|related_to|blocks`).
- Args: `card_id`, `link_to`, `kind`, `remove`, `list`.
- Scheduler hook (future goal): a `depends_on` card is only eligible for
  todo when its dependencies are in done. This is a genuinely new
  capability the folder workflow could never express.

**14. `board_comment`** — annotations.
- New migration: `card_comments` (`card_id`, `author`, `text`, `created`).
- Args: `card_id`, `add`, `list`.
- New capability: chat context that travels with the card — decisions,
  links, caveats — instead of living only in a chat transcript.

**15. `board_watch`** — block until terminal state.
- Args: `card_id`, `timeout_s`, `until` (`done|failed|any`).
- Polls the card and returns the final record + history. Lets a session
  say "queue it and tell me how it went" without manual polling.
- Caveat: a blocking tool call burns a loop step; for loop engines the
  better pattern may be "move to todo, then end the turn". Keep it, but
  chat-first.

## Suggested build order (if building everything)

1. Integration notes 1–3 + tools 1–6 (parity — unblocks chat-driven goal
   creation).
2. Tools 7, 8, 10 (insight, no schema changes).
3. Tools 9, 15.
4. Tools 11–14 (each is an independent migration + tool; pick by value).

## Goal mapping (built via the queue workflow)

| Goal file | Contents | Design refs |
|---|---|---|
| `12-registry-split.md` | chat vs loop registry split (board tools: chat only) | Mechanism |
| `13-board-tools-foundation.md` | board_path plumbing, store helper, intent signatures | Integration notes 1–3 |
| `13-board-tools-crud.md` | board_list/read/create/update/delete/move | Tools 1–6 |
| `14-board-tools-insight.md` | board_history, board_events, board_stats | Tools 7, 8, 10 |
| `15-board-tools-query.md` | board_query (guarded read-only SQL) | Tool 9 |
| `16-board-tools-search.md` | FTS5 migration + board_search | Tool 11 |
| `17-board-tools-tags.md` | tags migration + board_tag + list filter | Tool 12 |
| `18-board-tools-links.md` | card_links migration + board_link (no scheduler change) | Tool 13 (data only) |
| `19-scheduler-dependency-gating.md` | scheduler eligibility filter, blocked surfacing | Tool 13 (hook) |
| `20-board-tools-comments.md` | comments migration + board_comment | Tool 14 |
| `21-board-tools-watch.md` | board_watch | Tool 15 |

Order rationale: the registry split lands before any board tool is
registered (board tools go in the chat registry only); foundation
plumbing is shared-core work that the split preserves. Then CRUD
(unblocks chat-driven goal creation), then read-only insight (no schema
risk), then the independent migration+tool pairs. Links are split in
two: data model/tool first (inert), scheduler gating second (touches
core pick logic, deserves its own test suite).

## Open questions for iteration

1. Should `board_create column=todo` be allowed, or must every card pass
   through backlog deliberately? (Recommendation: allow it — chat
   sessions are the planner; backlog is for human triage.)
2. `board_query` safety: read-only enforcement is enough, or should the
   tool be restricted to a whitelist of named queries instead?
3. Which of the Group 3 enhancements are worth their migrations?
   (13 `depends_on` is the most powerful; 14 comments the cheapest.)
4. Should Group 1–2 tools be available to loop engines (a loop could,
   e.g., comment on its own card or read sibling cards), or chat-only for
   now? Registration in `tools/` makes them loop-visible by default;
   gating would need an allowlist in the engine.