# Board Flow: Scheduler & Coordinator

How work moves through the board, based on the `src/ralphman/scheduler` package
and `src/ralphman/coordinator/`.

```
                        ┌─────────────────────────────────────────────────────┐
                        │              BOARD (board.db)                       │
                        │                                                     │
                        │   backlog ──► todo ──► wip ──► done                 │
                        │                        └───► failed                │
                        │   Features: draft → running → complete              │
                        │              any status ──► archived ──► draft      │
                        │   attention = the needs_attention flag, not a      │
                        │   status (a flagged feature stays running)          │
                        └─────────────────────────────────────────────────────┘
                            ▲ read/write            ▲ read/write
        ┌───────────────────┴───────────┐   ┌───────┴──────────────────────┐
        │  SCHEDULER (daemon thread)    │   │  COORDINATOR (daemon thread) │
        │  one goal loop at a time      │   │  feature status + flagging   │
        └───────────────────────────────┘   └──────────────────────────────┘

 SCHEDULER LOOP (every ~1s poll)
 ───────────────────────────────
   1. Scan `todo` column
   2. Skip blocked cards        (card depends_on links not all `done`,
                                 or predecessor feature not `complete`)
   3. Ask coordinator hooks:
        eligibility(card)  ──► false? skip card
        order_key(card)    ──► FIFO by feature position
   4. Pick lowest-position eligible card
   5. Move card todo ──► wip, record started_at
   6. Run loop engine on a worker thread (cancel event wired)
   7. Apply result:
        complete ──► done   ──► calls on_card_done(card)   ─┐
        failed   ──► failed ──► calls on_card_failed(card) ─┤ inline hooks
        stopped  ──► failed ──► calls on_card_failed(card) ─┘ (scheduler thread)

 COORDINATOR HOOKS (run inline on the scheduler thread, but cheap)
 ─────────────────────────────────────────────────────────────────
   on_card_done:
     • all of the feature's cards done?
         yes ──► feature running ──► complete
         (an archived feature never rolls up — it stays archived)
   on_card_failed:
     • set feature `needs_attention` flag (feature stays running)
       flag auto-clears when no `failed` cards remain

 COORDINATOR HOUSEKEEPING THREAD (periodic, cheap only)
 ─────────────────────────────────────────────────────
   • refresh the needs_attention flag (clear when no failed cards remain)
   • watch-dispatcher sweep (backstop for manual DB moves)
   • startup: recover() — stale `wip` cards → failed (scheduler);
     stranded legacy `reviewing` features → complete/running remap

 THE BIG PICTURE — how work flows:
 ─────────────────────────────────
   todo card ──scheduler──► wip ──loop engine──► done
                                                  │
                                    all cards done? (coordinator rollup)
                                                  │
                                     feature running ──► complete

   A goal card that the work calls for is written by a human or a
   chat decomposition — the coordinator never creates cards.

   Adding a goal to a `complete` feature: flip the feature back to
   `running` (manual `feature_update`) first — the pickup rule
   requires `running`, so a goal added under a `complete` feature
   stays stranded in todo. The rollup then flips the feature back to
   `complete` when the new goal is done.

   Archiving (`POST /api/board/features/<id>/archive`): an archived
   feature is inert everywhere — its todo cards are never picked,
   the rollup never fires, a stale attention flag never halts the
   queue. It leaves the live columns and shows in the board view's
   Archive mode (a wrapping column fed by the paged
   `GET /api/board/features/archived` listing); unarchiving restores
   it as `draft`, and the feature resumes normal scheduler
   eligibility once started. Removal of the feature's git worktree
   stays an explicit action (`.../worktree/remove`) — archiving never
   touches it.
```

## Key design points

- **The coordinator's inline hooks stay cheap.** `on_card_done` only
  runs the rollup check (all of the feature's cards done?) and flips the
  feature to `complete` when it holds; `on_card_failed` only sets the
  `needs_attention` flag. The heavier attention refresh and watch sweep
  live on the housekeeping thread, so the scheduler stays free to pick
  up the next goal.
- **The coordinator gates the scheduler** via injected hooks
  (`eligibility`, `order_key`) — a feature with the `needs_attention`
  flag set blocks the whole queue (everything shares one repo/branch).
  Feature attention is flag-only: there is no `attention` status (the
  store vocabulary is `draft|running|complete|archived`, and the schema
  CHECK no longer lists `attention`). The halt is made visible: the
  scheduler status payload (GET `/api/scheduler/status` and the
  `scheduler_status` board event) carries a `halted` field naming the
  lowest-position flagged feature, and the board's system-status line
  renders it (`Halted: "<title>" needs attention`) with precedence
  Stopped > Halted > Working. How
  the `scheduler_status` event reaches the browser over SSE is covered
  in `docs/live-updates.md`.
- **Crash safety**: startup recovery moves stranded `wip` cards to
  `failed` and remaps stranded legacy `reviewing` features (stranded
  by a version predating the pipeline removal) to `complete` (all
  cards done) or `running` (work remains); the durable queue is
  at-least-once with per-consumer cursors.

## Feature history

A feature's history lives in the same append-only `card_history` table
as card movement, with the feature id as `card_id`: status transitions
(reason `create` / `status`), the attention-flag lifecycle
(`attention_set` / `attention_cleared`), and one `worktree_created`
row per successful worktree-creation episode (the hook's fresh create
under any branch-state outcome, or the linked-shared adoption; the
stale-path repair and failures append nothing). The `worktree_created`
rows carry a JSON `detail` object (`branch` + `worktree_path`); every
other row kind keeps `detail` NULL. The feature dialog's History tab
renders each row as its own timestamped line —
`date — worktree created (feature/<slug>) · <path>` for creation rows,
`date — from → to (reason)` for the rest (`card_history` survives
feature deletion by design, so the history outlives the row).

## Feature watches and the needs-attention flag

A feature watch is register-and-return: the chat parks its turn on the
watch call, and the dispatcher delivers the notification later as an
injected tool result. Two design points keep failure notification
reliable:

* **Flag-aware conditions.** A failed goal sets the feature's
  `needs_attention` flag while the feature's status stays `running`, so
  a status-only predicate would never fire. The dispatcher's `attention`
  condition is purely flag-driven (the condition name survives from the
  retired `attention` status; the status itself no longer exists) and
  fires `left_running` (`any`) on a terminal-ish status move *or* the
  flag; `complete` remains a pure status condition — a flagged feature
  is not complete. The delivered notification carries a trigger line
  naming the failed-goal cause when the flag (not a status move) fired
  the watch.
* **Eager routing of failed cards.** The dispatcher's event hook
  evaluates the parent feature as soon as a card lands in `failed`, so
  a watch fires at the failure moment instead of waiting for the
  periodic sweep (the sweep remains the backstop for manual DB moves).
  Idempotent fire keeps the eager path and the sweep from double-firing.

The evaluation is **accepted best-effort**: the flag may clear before
the dispatcher evaluates (e.g. the user resolves the failed card
first), in which case the subscription simply never fires — there is
no compensation. The user can always cancel a pending watch via the
UI.

## Board guidance in chat

A chat that gets board tools also gets a short usage note in every
system message. The chat registry is the only registry that offers the
board tools today, so only chat turns carry the note. It carries only
**mechanics** — the facts that prevent wrong actions: which columns the
scheduler owns, how features wrap goals and complete when their goals
are done, how watches park a turn, and a closing pointer at the skills.
The authoring playbooks (feature composition choreography, depends_on
chaining, worktrees and merging, goal-brief quality) live in the
`working-with-the-board` and `goal-drafting` skills under
`src/ralphman/skills/` — loaded on demand via `read_skill`, with the
level-1 listing riding the same gate. The note ends by pointing there
so a board-using chat knows the deeper guidance is one tool call away.

```
 CHAT TURN (board tools offered)
 ───────────────────────────────
   build_chat_messages assembles the system message:
     configured/default chatSystemPrompt
       + COMPACT_TOOL_NOTE + tool-precedence nudge
       + BOARD_GUIDANCE_NOTE          ◄── only when has_board_tool(specs)
       + skills level-1 listing       ◄── same board gate; omitted when empty
       + project-guidance section
```

The note is **appended, not folded into the default prompt** — the
same durability rationale as `COMPACT_TOOL_NOTE` and the
tool-precedence nudge: the default `chatSystemPrompt` is
user-overridable, so guidance living there would vanish whenever a
user configures one. Appending keeps the board contract in every
system message regardless of the prompt.

The gate is **registry-driven**: `build_chat_messages` checks the tool
specs the registry actually offers against the board-tool vocabulary
(`BOARD_TOOL_NAMES` — goal, board-wide, and feature tools, defined in
`tools/core/registry_names.py`) via `has_board_tool`. A registry
without board tools — and the classifier's trimmed-history path, which
passes no specs at all — gets nothing appended.

The skills are the authoritative machine-readable copy of the
playbooks; [writing-goals.md](writing-goals.md) remains the human
reference for goal authoring, distilled from the same material.
