# Goal 92 — Comment-reference convention: no goal/file numbers in code comments

## Context

The codebase carries ~800 comments and docstrings that reference
historical goal numbers ("goal 14", "goal 03", "pre-goal-18", ...).
These numbers are incoherent: padding is inconsistent (`goal 01` vs
`goal 1`), many referenced goals no longer exist as files, and the
numbering scheme is being replaced by board goal ids. Because every
loop iteration reads AGENTS.md and module docstrings, these dangling
numbers are fed into agent context and can cause wasted iterations
(hunting for a nonexistent "goal 14") or phantom cross-referencing.

Goals 93-96 clean the references out area by area. This goal lands the
convention first so the cleanup does not immediately re-dirty, and
fixes AGENTS.md's own dangling references (highest exposure: it is
injected into every loop).

## What to do

### 1. Add the convention to AGENTS.md

Add a short section (near the top, after the file-size section or
before commit hygiene) stating:

- Do not reference goal numbers, file numbers, or other ephemeral
  work-item identifiers in code comments or docstrings. Describe the
  change or the behavior instead ("extracted from the server monolith"
  not "goal 11 refactor").
- Historical provenance that carries meaning must be expressed without
  a number: describe *what* happened and *why it matters*, not which
  work item produced it.
- The convention applies to new code; existing references are being
  removed by a dedicated cleanup effort.

Keep it to a few lines — this is guidance, not a policy essay.

### 2. Fix AGENTS.md's own references

AGENTS.md currently contains at least two dangling references:
"an enforcement test (added by goal 11)" and the section heading
"Failure-logging discipline (goal 77)". Rewrite both to describe the
thing without the number (e.g. "an enforcement test" and "Failure-
logging discipline"). Verify no other numbered references remain in
AGENTS.md.

### 3. Do NOT touch other files

Goals 93-96 own the per-area cleanup. This goal touches only
AGENTS.md. Do not "helpfully" clean references elsewhere — that would
create merge conflicts with the queued goals.

## Constraints

- AGENTS.md is guidance text, not code; no tests are affected.
- Do not weaken or remove any existing guidance — the new convention
  is additive, and the two rewrites preserve meaning.
- Keep the addition concise; AGENTS.md is read every iteration, so
  every line costs context.

## Done when

- AGENTS.md contains the no-goal-numbers convention section.
- No `goal NN` / `goal-NN` references remain in AGENTS.md.
- No other files were modified (`git status` shows only AGENTS.md).
- Full suite green (trivially, but run it). Commit with a concise
  message.
