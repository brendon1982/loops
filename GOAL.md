# Goal: Board tools — insight (history, events, stats)

Add three read-only board tools as first-class tool calls, following the
same conventions as the existing board tools (TOOL_SPEC + pure function
returning a result string + registration in `TOOLS`, `execute_tool()`,
and `tool_metadata()` in the chat registry, `tools/chat_registry.py` —
board tools are chat-only, never registered for the loops).

## Tools to add (one module each under `tools/`)

1. **`board_history`** — card movement history.
   - Args: `card_id` (history for one card, oldest first), or board-wide
     when `card_id` is omitted (newest first, with `limit`/`offset`).
   - Surfaces the `card_history` table: from/to column, reason
     (`create|user|scheduler|recovery|stop`), exit status, error,
     timestamp. Resolve `card_id` to a title in the output so the log is
     readable even after a card is deleted.

2. **`board_events`** — a card's loop event stream.
   - Args: `card_id`, optional `iteration`, `kind` filter, `after`
     (return events with seq greater than this), `limit`.
   - Reads the `events` table from the card's goal database (SQLite is
     the source of truth; the filesystem archive is derived and must not
     be read here).
   - Output: events in seq order with seq, iteration, kind, step,
     payload (parsed JSON when valid, raw text otherwise), created.

3. **`board_stats`** — canned aggregates over the board.
   - Args: `since_days` (optional; restrict to cards created/updated in
     the window).
   - Output: card counts per column; completion vs failure rate over
     finished cards; median and mean iteration count per done card
     (from the per-card `iterations` tables); oldest backlog item age in
     days; cards started/finished in the window.

## Constraints

- Read-only: these tools must never mutate any database.
- Use the defensive store helper; a missing or broken store produces an
  `error: ...` result string, never an exception escaping the tool.
- Bound all outputs (sensible default limits, explicit truncation
  markers) so results stay model-readable.
- Stdlib only.

## Definition of done

- All three tools are registered and dispatchable through
  `execute_tool()`.
- Unit tests cover: per-card vs board-wide history, deleted-card history
  still readable, event filtering (iteration/kind/after/limit), stats
  correctness against a seeded fixture board (including the empty-board
  case), and read-only enforcement (no writes occur).
- All existing tests pass, plus the new ones.