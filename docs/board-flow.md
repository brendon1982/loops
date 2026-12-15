# Board Flow: Scheduler & Coordinator

How work moves through the board, based on `ralphman/scheduler.py`,
`ralphman/coordinator/`, and `ralphman/pipeline_consumer.py`.

```
                        ┌─────────────────────────────────────────────────────┐
                        │              BOARD (board.db)                       │
                        │                                                     │
                        │   backlog ──► todo ──► wip ──► done                 │
                        │                        └───► failed                │
                        │   Features: draft → running → reviewing → complete  │
                        │                              └──► attention         │
                        └─────────────────────────────────────────────────────┘
                            ▲ read/write            ▲ read/write
        ┌───────────────────┴───────────┐   ┌───────┴──────────────────────┐
        │  SCHEDULER (daemon thread)    │   │  COORDINATOR (daemon thread) │
        │  one goal loop at a time      │   │  feature lifecycle "brain"   │
        └───────────────────────────────┘   └──────────────────────────────┘

 SCHEDULER LOOP (every ~1s poll)
 ───────────────────────────────
   1. Scan `todo` column
   2. Skip blocked cards        (depends_on links not all `done`)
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
         yes ──► feature running ──► reviewing
                publish `feature.reviewable` on the DURABLE QUEUE ──► (returns fast)
   on_card_failed:
     • set feature `needs_attention` flag (feature stays running)
       flag auto-clears when no `failed` cards remain

 PIPELINE CONSUMER (separate daemon thread)
 ──────────────────────────────────────────
   reads `feature.reviewable` events from the durable queue, one at a time
        │
        ▼
   Coordinator.run_pipeline(feature)          ◄── never on the scheduler thread
        │
        ├─ run each configured review step in order (agent runner)
        ├─ run consolidation agent (review registry + propose_goal)
        └─ materialize results:
             proposals exist ──► each becomes a goal card in `todo`
                                 feature reviewing ──► running   (loop continues!)
             zero proposals  ──► feature reviewing ──► complete  (clean round)
             round cap hit   ──► feature ──► attention (halt)

 COORDINATOR HOUSEKEEPING THREAD (periodic, cheap only)
 ─────────────────────────────────────────────────────
   • refresh attention flag (clear when no failed cards remain)
   • watch-dispatcher sweep (backstop for manual DB moves)
   • startup: recover() — stale `wip` cards → failed (scheduler),
     stale `reviewing` features → attention + `pipeline.interrupted` event

 THE BIG PICTURE — how work flows:
 ─────────────────────────────────
   todo card ──scheduler──► wip ──loop engine──► done
                                                  │
                                    all cards done? (coordinator rollup)
                                                  │
                                     feature.reviewable event (durable queue)
                                                  │
                                     pipeline consumer runs review
                                                  │
                                     proposals ──► NEW todo cards ──┐
                                                  ▲                 │
                                                  └── back to the ──┘
                                                      scheduler loop
```

## Key design points

- **The scheduler never runs a pipeline.** The `on_card_done` hook only
  flips the feature to `reviewing` and publishes an event; the heavy
  review work happens on the dedicated **pipeline-consumer thread**
  (`ralphman/pipeline_consumer.py`), so the scheduler stays free to pick
  up the next goal.
- **The coordinator gates the scheduler** via injected hooks
  (`eligibility`, `order_key`) — a feature in `attention`/`reviewing`, or
  with the `needs_attention` flag, blocks the whole queue (everything
  shares one repo/branch).
- **It's a loop**: pipeline proposals materialize as new `todo` cards,
  which the scheduler picks up again — until a round comes back clean
  (feature `complete`) or the round cap trips (feature `attention`).
- **Crash safety**: startup recovery moves stranded `wip` cards to
  `failed` and stale `reviewing` features to `attention`; the durable
  queue is at-least-once with per-consumer cursors.

## Feature watches and the needs-attention flag

A feature watch is register-and-return: the chat parks its turn on the
watch call, and the dispatcher delivers the notification later as an
injected tool result. Two design points keep failure notification
reliable:

* **Flag-aware conditions.** A failed goal sets the feature's
  `needs_attention` flag while the feature's status stays `running`, so
  a status-only predicate would never fire. The dispatcher's predicate
  therefore treats the flag as an attention-ish trigger: the
  `attention` and `left_running` (`any`) conditions fire on a terminal-ish
  status move *or* the flag; `complete` remains a pure status
  condition — a flagged feature is not complete. The delivered
  notification carries a trigger line naming the failed-goal cause
  when the flag (not a status move) fired the watch.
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
board tools today, so only chat turns carry the note. It summarizes
the contract behind the flow above — which columns the scheduler owns,
how features wrap goals and trigger the review pipeline, and how
watches park a turn — so the model can compose and steer board work
without seeing the engine internals.

```
 CHAT TURN (board tools offered)
 ───────────────────────────────
   build_chat_messages assembles the system message:
     configured/default chatSystemPrompt
       + COMPACT_TOOL_NOTE + tool-precedence nudge
       + BOARD_GUIDANCE_NOTE          ◄── only when has_board_tool(specs)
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

The note's goal-brief paragraph (write the goal body as a complete
brief, because the loop agent sees nothing but the card) is the
chat-side mirror of the goal-authoring guidance in
[writing-goals.md](writing-goals.md).
