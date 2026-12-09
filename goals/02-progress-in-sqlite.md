# Goal C: Progress in SQLite — `progress` table, `progress_update` tool, engine rewrite

The ralph2 loop records its progress between iterations through a
`PROGRESS.md` file: the engine embeds the file in the system prompt
(`ralph/context.py`), the model updates it via `write_file`/`edit_file`
during the end-of-iteration progress phase, and the engine appends
stuck/blocked notes to it (`ralph/progress_notes.py`). The goal is to
replace all of that with SQLite: progress lives in the card's goal
database, the model updates it through a dedicated `progress_update`
tool call, and the engine writes its diagnostic notes through the same
store. The filesystem is no longer part of the loop's progress path.

Depends on Goal 0 (`00-decouple-ralph2-from-v1.md`): v2 must already own
its prompts/notes modules. Goal A is independent but touches the same
files; do this goal after Goal A to avoid merge pain.

## What to build

1. **Schema: `progress` table in the goal DB.**
   - Append migration (version 5 of `GOAL_SCHEMA`) to
     `ralphman/migrations/board_migrations.py`: single-row table
     (`id INTEGER PRIMARY KEY`, `text TEXT NOT NULL DEFAULT ''`,
     `updated REAL`). Append-only; add a step-up test.

2. **`ralph2/progress_store.py` — the store.**
   - `ProgressStore(db_path)` migrates the goal DB on construction (same
     pattern as `ralph2/sinks.py::SqliteEventSink`).
   - `read()` → current text; `read_for_prompt()` → text capped at 20 000
     characters with a truncation marker (mirroring the old
     `ralph/context.read_text` behaviour), placeholder when empty.
   - `append(section)` → blank-line-joined append (mirroring
     `ralph/progress_notes.append_progress_section` semantics).
   - `replace(text)` → wholesale rewrite.
   - `append_note(section)` → engine diagnostic notes (stuck/blocked).
   - Read-modify-write in one `BEGIN IMMEDIATE` transaction via
     `tools/sqlite_conn` (per-write connect, WAL — same discipline as
     the event sink).

3. **New tool: `tools/progress_update.py`.**
   - Tool spec: `mode` (`append` default | `replace`), `content` (text
     to append, or full new text for replace-without-hunks), `edits`
     (exact-match `{find, replace}` hunks for replace, mirroring
     `edit_file` discipline: each find must match exactly once).
   - Caps mirroring the file tools: content ≤ `maxWriteSize`-style byte
     cap (default 1 MB), hunks ≤ `maxEditHunks`-style cap (default 50).
   - Pure module: takes `read`/`write` callables; the engine wires them
     to the `ProgressStore`. Returns model-visible result strings
     ("progress appended (N characters)", hunk failure errors, etc.).
   - **Registry isolation:** do NOT add the spec to
     `tools/loop_registry.py::TOOLS` (v1 reads that list). Give v2 its
     own tool list — e.g. a new `tools/loop_registry_v2.py` or a
     parameter to `make_execute_tool`/`make_tool_metadata` in
     `tools/core.py` — so v1's view of the tools never changes. The
     dispatch branch in `tools/core.py` is additive and shared.
   - **Duplicate detection:** `tools/intent.py::operation_key` hashes
     non-`run_command` tools by exact arguments, so an identical repeated
     `progress_update` would trip the duplicate ladder. Decide and
     implement: either exempt `progress_update` from the ladder (it is
     expected to repeat across iterations) or key it by mode only.
     Document the choice in the module docstring.

4. **Engine changes (`ralph2/engine.py`).**
   - `run_loop` gains a `progress_store` parameter (optional). When
     present:
     - the system prompt's progress section comes from
       `progress_store.read_for_prompt()` instead of reading
       `PROGRESS.md`;
     - stuck/blocked diagnostics go through
       `progress_store.append_note(...)` instead of the file helpers
       (the v2 `progress_notes` module from Goal 0 can be deleted or
       kept as the file-based fallback);
     - `progress_update` tool calls are routed to the store (the tool
       executes with the store's read/write wired in).
   - When `progress_store` is None (standalone CLI use, tests), keep the
     file-based fallback so `python -m ralph2`-style runs still work.
   - The progress phase mechanics are unchanged: same step budget split
     (`max_steps - progress_steps`), same `progress_phase` event, same
     rule that COMPLETE/BLOCKED markers are ignored during the phase.

5. **Prompt rewrite (`ralph2/prompts.py`).**
   - `progress_message()`: rewritten for the tool — update the progress
     record via `progress_update` (append a section, or replace with
     hunks), record what this iteration accomplished, the current state,
     and the concrete next step; keep the no-git-writes and
     no-COMPLETE/BLOCKED-in-phase rules; drop all `PROGRESS.md`/file
     wording.
   - `reflection_message()`: unchanged unless it references files.
   - The v2 default system prompt text (Goal A's `loopPrompt` default)
     gets the matching wording update: progress lives in the goal
     database, updated via `progress_update`, never via file tools.

## Acceptance criteria

- [ ] Goal DB schema has the `progress` table (migration 5, append-only);
      step-up test passes.
- [ ] `ProgressStore` unit-tested: read/append/replace/append_note,
      prompt cap + truncation marker, empty placeholder, concurrent
      read-modify-write safety.
- [ ] `progress_update` tool unit-tested: append, replace-with-content,
      replace-with-hunks (success, find-not-found, find-matches-twice,
      too-many-hunks, oversize content), invalid mode.
- [ ] The tool is **not** visible to v1: `tools/loop_registry.py::TOOLS`
      is unchanged and v1 tests pass untouched.
- [ ] Engine tests: with a `ProgressStore`, a full run writes progress
      to the goal DB (queryable via the store), stuck/blocked notes land
      in the store (not on disk), and no `PROGRESS.md` is read or
      written on the v2 path. Without a store, the file fallback still
      works.
- [ ] The progress-phase event sequence is preserved
      (`progress_phase` at step `work_steps + 1`, markers ignored in
      phase).
- [ ] The v1 loop is untouched: no changes under `ralph/`, v1 tests pass.
- [ ] Full test suite passes.

## Additional information

- The scheduler (`ralphman/scheduler.py`) is not affected: it only moves
  cards and writes lifecycle fields to the board DB. The wiring change
  is in `ralphman/scheduler_service.py::_run_card_loop`, which constructs
  the `ProgressStore` from `card["goal_db"]` and passes it to `run_loop`
  alongside the sink.
- `ralphman/log_exporter.py` exports events from the goal DB and does
  not read `PROGRESS.md` — no change needed.
- The UI (`ralphman/static/js/board.js`, `runs.js`) renders the
  `progress_phase` event by kind; the event kind is unchanged, so no UI
  change is required. Showing the stored progress text in the card panel
  is a possible follow-up, not part of this goal.
- `ralph/progress_notes.py` stays for v1 (file-based DR loop). The v2
  copy made in Goal 0 becomes the fallback path only.
