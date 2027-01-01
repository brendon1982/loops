---
name: working-with-the-board
description: How to compose, sequence, and steer board work — features, goals, depends_on chains, watches, and goal-brief quality. Load before creating or orchestrating goals.
---

# Working with the board

The shared task board organizes work as features and their child
goals. This is the authoring playbook: how to compose a
feature, sequence its goals, and steer running work. This skill is
the authoritative machine-readable copy of the board playbooks; any
human-facing doc on the same material is a reference, not the source.

## Board mechanics

A goal moves through columns: backlog -> todo -> wip -> done/failed.
You never move goals to wip or done yourself — the scheduler runs a
goal automatically and records the outcome. `goal_stop` is the manual
lever: it cancels a running goal's loop. `goal_update` only works on
backlog goals; `goal_move` out of a column the scheduler owns is
refused.

**The pickup rule is a conjunction — all of it, every time:** a goal
runs only when (1) it is in **todo**, (2) its **feature is running**,
(3) no feature carries the needs-attention flag (any flagged feature
halts the whole queue), and (4) its feature is not gated
by an incomplete `depends_on` predecessor feature. Being in todo
alone schedules nothing: a goal in todo under a draft feature is
stranded, not queued.

Every goal belongs to a feature (`feature_id` is required on
`goal_create`). `feature_create` returns the new feature's id — that
id is the only valid `feature_id` for `goal_create`. Never invent or
guess one. Because `goal_create` depends on `feature_create`'s
return value, the two calls are not independent and must not be
batched in the same tool block. Features track the bigger lifecycle:
draft -> running -> complete; a failed goal under a running feature
sets the needs-attention flag, which halts the queue until the
failure is resolved.

## Feature composition choreography

When composing a feature:

1. Create it in **draft** with `feature_create` (there is no
   starting-status parameter — every feature starts in draft); compose
   it fully there, with its goals in the correct columns.
2. Once the feature is fully composed, flip it to **running** with
   `feature_update` — this step is load-bearing, not bookkeeping: the
   feature status is part of the pickup rule, so a goal in todo under a
   non-running feature never runs.
3. Move the goals you want the scheduler to run into **todo**.

If the goals are linked with `depends_on`, move them all to todo at
once: the scheduler sequences them and skips a goal until its
dependencies are done, so you do not promote them one at a time as
each finishes. A feature completes on its own once all of its goals
are done; a failed goal under a running feature flags it for
attention.

To add a goal to a feature that has already reached **complete**,
flip the feature back to **running** first (`feature_update`), then
create the goal and promote it. The pickup rule requires status
running, so a goal added under a complete feature is stranded in
todo and never scheduled. Do not rely on the auto-complete rollup to
rescue the feature: it fires when a goal finishes, not when one is
added. (Once the new goal reaches done, the coordinator flips the
feature back to complete — the rollup working as designed.)

A review of completed work feeds the comment-and-send-back loop below
(see "Review and rework"): findings attach as `goal_comment`s on the
existing goals rather than becoming new ones. Findings can be
**distributed in one pass** — each routed to the done goal whose area
it touches, and only those goals moved back to todo, keeping each fix
with its original scope instead of stranding it as an orphan goal.
Reserve new goals for work that is durable, large, or needs its own
depends_on sequencing.

## Ordering: links, not prose

Ordering lives in links (`depends_on`), not in prose — `depends_on`
is the sole sequencing edge (read from the dependent toward its
prerequisite; there is no `blocks` kind). An inverted link is a cycle,
not a reorder: after linking a chain, verify the direction from each
goal's own perspective (`goal_link` with no args lists its links — the
dependent should show `out depends_on <prerequisite>`) before promoting
anything to todo. At
the goal level, the scheduler skips a goal until its `depends_on`
links are done — this is what lets you queue a whole linked chain
into todo at once instead of promoting each goal as its predecessor
finishes. At the feature level, a `depends_on` link gates the whole
feature: the scheduler skips the dependent feature's goals until the
predecessor feature completes.

The manual gate is the fallback for dependencies you leave unlinked
(e.g. when the dependent needs something the link cannot express):
hold the dependent feature in draft / its goals in backlog until the
predecessor's branch is merged into the trunk, because its own worktree
would otherwise be cut from a stale trunk. (Trunk = the repository's
primary integration branch — `master`, `main`, or whatever it is
named; check, do not assume.) Link them instead whenever
the dependency is real — the scheduler then gates the group for you.

### Linked-feature groups: the short composition recipe

When the dependency between two features is real, prefer linking —
and then your job as orchestrator collapses to:

1. Create BOTH features with their goals (the dependent's goals can
   go straight to **todo**: the scheduler skips them until the
   predecessor feature completes).
2. `feature_link` the dependent to its predecessor (`depends_on`).
3. `feature_watch` the DEPENDENT feature (the last one to finish) and
   park the turn.
4. When the watch fires, do the merge choreography once for the whole
   group, then remove the shared worktree explicitly.

No per-feature manual gate, no promoting goals one feature at a time,
no separate merge per feature — the link plus the shared worktree
replace all of it. The manual gate exists ONLY for dependencies you
leave unlinked (e.g. when the dependent needs something the link
cannot express). Never fall back to the unlinked playbook by habit
just because it is familiar; check for links first.

Use `goal_comment` to steer the loop: comments you add are sent to the
loop by default and reach the goal's next iteration, never the
running one. The canonical rework cycle built on this channel is the
review-and-rework loop below.

`board_search` is the FTS entry point for finding goals,
`board_query` for SQL-level inspection, `board_stats` for aggregates.

## Watches park the turn

Registering a `goal_watch` or `feature_watch` parks the turn: the call
is executed, but no tool result is returned in it and the turn ends
there — do not expect to continue after a watch call. When the watch
condition fires, the dispatcher appends the result against that same
call and starts a new turn; respond to the notification then. Never
poll a watched condition — the watch is the mechanism. Both watches
offer two `until` conditions:

- `any` (default) — the watched goal/feature reaches a terminal
  outcome: for a goal it leaves `wip` (done or failed); for a feature
  it leaves `running` (complete, draft, archived) or the needs-attention
  flag gets set (a goal failed underneath it).
- `iteration_completed` — fires when any iteration of the watched
  target's goal finishes, whatever that iteration's status (including
  an errored iteration or the run completing). It is one-shot: the
  subscription is consumed when it fires, so re-register (another
  `iteration_completed` or `any`) if you want continued coverage.

The watch survives restarts; if the watched target is deleted before
the condition fires, the watch expires silently.

## Review and rework: the comment-and-send-back loop

A goal reaching done is a claim, not a verdict. This micro workflow
lets the orchestrator (or a reviewer it delegates to) review finished
work and send the goal back for the findings to be addressed — the
same primitives, composed:

A stopped or interrupted loop (user stop, server restart) can leave its
iteration's uncommitted or half-applied changes behind, and the findings
it produced may exist only in its progress note. The next run of that
goal (or of any goal touching the same tree) must re-check `git status`
before trusting a note about half-applied edits, and re-derive lost
fixes rather than assume they survived.

1. **Watch for completion.** Register a `goal_watch` (or a
   `feature_watch` when reviewing at feature level) on the goal and
   park the turn. The watch firing is the review trigger — never poll.
2. **Review.** Either review the diff yourself (`run_command` git log /
   diff against the feature branch, read the code, run the tests) or
   spawn a sub-agent whose brief is the review assignment — the goal
   body plus what to check. The sub-agent's digest lands against its
   call and resumes the turn; that digest is your review verdict.
3. **Action the verdict.**
   - Work is acceptable: leave it done and move on.
   - Findings remain: `goal_comment` the goal with the feedback, then
     `goal_move` it back to **todo** so the scheduler re-runs it.
     The comment reaches the loop on the next iteration, so the loop
     sees the original goal body plus the comment telling it what to
     fix. When the rework goal reaches done, review again — the cycle
     repeats until the verdict is accept or you escalate.

Choreography details that bite:

- **The feature must be running for the goal to be picked up again.**
  If the feature auto-completed (all goals done), flip it back to
  **running** before or right after moving the goal to todo — the same
  recipe as adding a goal to a complete feature.
- **Comments are the only steering channel once a goal leaves
  backlog.** `goal_update` works on backlog goals only; the goal body
  is frozen at that point. So the comment must be a complete,
  actionable brief of the findings: the specific issues, the files or
  behaviors involved, and how each is resolved. "Address the review
  comments" is not enough — write the findings in.
- **Bound the cycle.** A review loop that ping-pongs is a signal the
  goal is mis-scoped, not that the loop is slow. Cap review rounds;
  when the cap is hit, move the goal to **failed** (or comment what
  is blocking and escalate) instead of starting another round.
- **Scope each goal's verification to what it can prove.** A goal whose
  success criterion references a suite or proof that only a later goal
  can satisfy will chase red and stall. Keep cross-cutting proofs (e.g.
  cross-implementation parity) in a final goal. When re-scoping a
  mis-scoped goal, remember `goal_update` edits backlog goals only —
  move the goal back to backlog to correct its body, or use a comment
  for everything else.

This workflow is deliberately orchestrator-driven: the scheduler never
reviews anything. It plugs into other playbooks wherever a finished
result should be verified before it counts — including reviewing work
a sub-agent reported back.

## Goal-brief quality

When you create or refine goals for work the scheduler should pick
up, write the goal body as a complete brief: a verifiable objective,
the concrete files/state involved, scope boundaries, and how
completion is proven. The loop agent sees nothing but the goal. The
`goal-drafting` skill carries the full five-part formula.

## Worktrees and merging

Features run in git worktrees: when a feature's first goal enters
wip, the coordinator creates a worktree and a branch
(`feature/<feature-id>`) off the source checkout, and every goal
under that feature commits to that branch — never to the trunk, and
never merged or pushed by the loop. (Trunk = the repository's primary
integration branch, whatever it is named — `master`, `main`, etc.)
Consequences for you when sequencing features:

1. A feature's commits are NOT on the trunk until someone merges the
   branch — the merge is a manual step, and it follows a
   reconcile-first sequence: merge the trunk INTO the worktree, run
   the full test suite against the reconciled state, and only then
   merge the worktree branch INTO the trunk. The trunk should only
   ever receive merges that are known-good. Two more steps are
   mandated as part of that sequence:
   - **Trunk-identity check, immediately before merging into the
     trunk.** Record the commit the reconciled suite ran against, then
     compare it with `git rev-parse` at merge time. If the trunk has
     moved, merge the new trunk into the worktree, re-run the full
     suite, and re-verify the identity before merging. A green suite
     only proves the reconciled state was good, not that the trunk is
     still at it.
   - **Post-merge fast gates on the trunk.** After every merge into
     the trunk, run the repo's static gates there (ruff, semgrep,
     file-size guardrail — seconds, not minutes). A failure means an
     immediate follow-up fix, never a silently broken trunk.
2. This matters most when features run in parallel: independent
   features can run simultaneously and each reconciles the trunk
   before merging out. A linked feature whose predecessor already has a
   worktree ADOPTS it — the whole linked group commits to one branch
   and merges once (see the recipe above), so the dependent feature
   can build on the predecessor's code even though a goal being
   'done' means committed on the branch, NOT merged to the trunk.
   Features you leave unlinked still rely on the manual gate.
3. Worktree cleanup is explicit-only — removing a worktree is a
   deliberate step, never automatic on feature completion.

Use the board tools for board state; use `run_command` (git) for the
repository side of feature lifecycle.
