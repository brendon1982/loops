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
