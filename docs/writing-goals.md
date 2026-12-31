# Writing a goal

The authoritative machine-readable copy of this recipe is the built-in
`goal-drafting` skill (`src/ralphman/skills/goal-drafting/SKILL.md`) — this
document stays the human reference; keep the two in sync (this repo is
the authored origin).

How to write a good goal card on the board. The goal body is the
complete brief a fresh-context loop agent gets when it picks up the
card — the agent has no memory of previous iterations and no access
to your conversation, so anything it needs to know must be in the
card.

## The formula

A goal body has five parts, in this order. Parts 1–2 are mandatory;
the rest are included when they carry information.

### 1. Title (one line)

A short imperative summary of the outcome, not the activity.
"Retire the v1 loop and feeder" over "Work on removing legacy code."
No goal numbers or work-item ids in the title.

### 2. Objective — what "done" means

One or two sentences describing the **verifiable end state**. This is
the promise the loop is checked against: a run completes when it can
demonstrate this state, and fails when it provably cannot reach it.

Write it so a stranger could tell whether it was achieved without
reading the rest of the card.

> Bad: "Improve the health screen."
> Good: "The health screen uses the full window width with a
> responsive key/value grid; structural DOM tests cover the layout."

### 3. Current state — where things live

The files, modules, and behaviors the agent will touch, distilled
from actual inspection (not guessed). Name the concrete paths and the
relevant entry points. This is the highest-value section: it collapses
the agent's exploration phase.

Include the *shape* of the problem here ("the row layout collapses the
data column") only if you have actually diagnosed it; otherwise write
"What to investigate" instead and let the agent find it.

### 4. What to do (and not do)

The work, split into concrete items where possible:

- **What to fix/change** — specific enough that two competent agents
  would land the same behavior.
- **Scope boundaries** — what is explicitly out of scope. Equally
  important as the "what": a loop agent will happily "helpfully"
  refactor the endpoint you asked it to leave alone unless you fence
  it in.
- **Constraints** — project rules the agent must honor (reuse existing
  CSS variables, no new dependencies, no behavior changes in a pure
  refactor, etc.).

### 5. Tests and verification

How completion is proven:

- Which tests cover the change (existing pattern to follow, new tests
  to write).
- The bar: usually "the full suite passes before completing" per
  AGENTS.md.
- For UI work without a screenshot harness, say what structural
  assertions to make.

## Optional sections

- **Tags** — for filtering and triage on the board.
- **Links** — `depends_on` when the goal cannot start or finish in
  isolation. Ordering lives in the `depends_on` links, not in prose.
- **Description** — a one-line summary shown in board list views.

## Anti-patterns

- **Vague objectives** — "polish", "clean up", "improve" without a
  measurable end state. The loop cannot promise against it.
- **Unbounded scope** — no scope boundaries means the agent expands
  the change. Fence every goal.
- **Steps that encode a diagnosis you haven't made** — if you haven't
  looked, write "diagnose first", not a fix for a guessed cause.
- **Ephemeral identifiers** — no goal numbers, card ids, or file
  numbers in the goal text or in code the goal produces (AGENTS.md).
- **Restating AGENTS.md** — project conventions apply automatically;
  only call out goal-specific constraints.

## Reference example

The shape a well-scoped goal takes (condensed):

```markdown
# Title: Retire the feeder log tail helpers from goals_api

## Objective
`goals_api` exposes only runs/log-history helpers; no feeder log
reading remains, and the module docstring matches.

## Current state
`goals_api.py` owns `read_log`/`clear_log` against
`paths.FEEDER_LOG` (lines ~261-279). The only callers are the
feeder status endpoints in `server.py`.

## What to do
- Delete `read_log`/`clear_log` and the `LOG_TAIL_BYTES` export.
- Scope boundaries: do not touch the runs helpers in the same module.

## Tests
- The server tests covering the deleted endpoints are removed with
  them; named survivors cover the runs-log paths.
```

## Where goals come from

Goals are board cards under a feature, created by a human or by a
chat decomposition of a larger request (the chat's board tools include
goal/card creation). Goal bodies should carry the same
objective/scope/tests content as the formula above.
