---
name: working-with-the-board
description: How to compose, sequence, and steer board work — features, goals, depends_on chains, watches, and goal-brief quality. Load before creating or orchestrating cards.
---

# Working with the board

The shared task board organizes work as features and their child
goals (cards). This is the authoring playbook: how to compose a
feature, sequence its goals, and steer running work. This skill is
the authoritative machine-readable copy of the board playbooks; any
human-facing doc on the same material is a reference, not the source.

## Board mechanics

A goal moves through columns: backlog -> todo -> wip -> done/failed.
You never move goals to wip or done yourself — the scheduler picks
todo cards automatically and records the outcome. `goal_stop` is the
manual lever: it cancels a running goal's loop. `goal_update` only
works on backlog cards; `goal_move` out of a column the scheduler
owns is refused.

Every goal belongs to a feature (`feature_id` is required on
`goal_create`). Features track the bigger lifecycle: draft -> running
-> complete, with attention for trouble.

## Feature composition choreography

When composing a feature:

1. Create it in **draft** with its goals in **backlog** (the scheduler
   only picks up todo cards).
2. Flip the feature to **running**.
3. Move the goals you want the scheduler to run into **todo**.

If the goals are linked with `depends_on`, move them all to todo at
once: the scheduler sequences them and skips a card until its
dependencies are done, so you do not promote them one at a time as
each finishes. A feature completes on its own once all of its goals
are done; a failed goal under a running feature flags it for
attention.

## Ordering: links, not prose

Ordering between goals lives in links (`depends_on` / `blocks`), not
in prose: the scheduler skips a card until its `depends_on` links are
done. This is what lets you queue a whole linked chain into todo at
once instead of promoting each goal as its predecessor finishes.

Use `goal_comment` to steer the loop: comments you add are sent to the
loop by default and reach the goal's next iteration, never the
running one.

`board_search` is the FTS entry point for finding cards,
`board_query` for SQL-level inspection, `board_stats` for aggregates.

## Watches park the turn

Registering a `goal_watch` or `feature_watch` parks the turn: the call
is executed, but no tool result is returned in it and the turn ends
there — do not expect to continue after a watch call. When the watch
condition fires, the dispatcher appends the result against that same
call and starts a new turn; respond to the notification then. Never
poll a watched condition — the watch is the mechanism.

## Goal-brief quality

When you create or refine goals for work the scheduler should pick
up, write the goal body as a complete brief: a verifiable objective,
the concrete files/state involved, scope boundaries, and how
completion is proven. The loop agent sees nothing but the card. The
`goal-drafting` skill carries the full five-part formula.

## Worktrees and merging

Features run in git worktrees: when a feature's first goal enters
wip, the coordinator creates a worktree and a branch
(`feature/<feature-id>`) off the source checkout, and every goal
under that feature commits to that branch — never to master, and
never merged or pushed by the loop. Consequences for you when
sequencing features:

1. A feature's commits are NOT on master until someone merges the
   branch — the merge is a manual step, and it follows a
   reconcile-first sequence: merge master INTO the worktree, run the
   full test suite against the reconciled state, and only then merge
   the worktree branch INTO master. Master should only ever receive
   merges that are known-good.
2. This matters most when features run in parallel: independent
   features can run simultaneously and each reconciles master before
   merging out. NOTE: `depends_on` links exist only between goals
   (cards), not between features, and a goal being 'done' means
   committed on its feature branch — NOT merged to master. So when
   one feature's work needs another feature's CODE, the scheduler
   will not gate it for you: hold the dependent feature in draft /
   its goals in backlog until the predecessor's branch is merged into
   master, because its worktree would otherwise be cut from stale
   master.
3. Worktree cleanup is explicit-only — removing a worktree is a
   deliberate step, never automatic on feature completion.

Use the board tools for board state; use `run_command` (git) for the
repository side of feature lifecycle.
