# Goal 43: `search_file` prompt tuning and end-to-end verification

Goals 40–42 built and registered the `search_file` tool. This goal is
the soft layer: tune the prompt nudge so the small model actually uses
the tool for locate-and-show tasks, verify end-to-end, and keep the
docs consistent.

Depends on Goals 40, 41, and 42.

## What to build

### 1. Refine the prompt nudge

Goal 41 added a first-pass nudge to the loop prompt. Refine it based on
the observed failure mode: the model drifts across many slightly
different greps instead of committing to a hypothesis. The nudge should
steer toward:

- using `search_file` (with `context_lines`) instead of grep/sed chains
  for locating code;
- after a few searches for the same concept, reading the region
  directly with `read_file` rather than issuing more searches;
- optionally, a one-line example of the preferred call shape.

Keep it concise — steer, do not bloat. If the chat prompt enumerates
tools, keep it consistent with the loop prompt.

### 2. End-to-end verification

Run a short loop iteration (or a manual test harness) where the task
requires finding a function in a large file (e.g. locate `wireStream`
in `ralphman/static/js/board.js` and understand its body). Confirm:

- the model reaches for `search_file` rather than grep/sed chains;
- the result includes the surrounding code (context lines), not just
  the match line;
- the duplicate ladder does not false-positive on a single legitimate
  search.

Record the observation in PROGRESS.md (which tool the model chose and
how many steps it took).

### 3. Documentation consistency

- If `README.md` or `PROMPT.md` enumerate the tool set, add
  `search_file` so the docs match the registered tools.
- Ensure the tool description in `TOOL_SPEC` (from Goal 40) reads well
  alongside the others.

## Constraints

- Do NOT change the tool implementation (Goal 40), registration
  (Goal 41), or intent signature (Goal 42) — this goal only tunes
  prompts, verifies, and documents.
- Do NOT remove or weaken any existing tool guidance.
- The end-to-end check is observational; do not add new automated test
  infrastructure unless it is trivial.

## Acceptance criteria

- The loop (and chat) prompt nudge is refined and concise.
- An end-to-end run shows `search_file` being used for a locate-and-show
  task, with the observation recorded.
- `README.md` / `PROMPT.md` (where tools are listed) include
  `search_file`.