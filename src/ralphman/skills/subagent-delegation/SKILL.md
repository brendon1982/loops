---
name: subagent-delegation
description: The delegation playbook — when to hand work to a subagent instead of doing it inline or putting it on the board, and how to write the brief it cannot ask questions about.
---

# Subagent delegation

A subagent is an autonomous worker you spawn with the `subagent` tool.
It works the task in its own run and files its outcome with the
`subagent_report` tool — that is the REQUIRED final act of a run; one
that ends without filing is treated as failed. The spawn call parks
the conversation: the run starts in the background, and when it
finishes a digest of its outcome is appended against the call. One
call per independent task; batch several calls in one message — each
run gets its own digest, and the conversation resumes once the whole
batch has settled.

Every spawn also carries a mandatory `workspace` parameter: the
absolute path of an existing directory the subagent works in — its
file tools and shell commands operate against it. The scope is per
spawn and does NOT inherit from this chat's own directory, so the
run can work anywhere you point it: a git worktree, a sibling
checkout. Name the directory in the spawn call, and state it in the
brief too (the subagent sees only the brief): an absolute path in
the objective and current state, so nothing has to be guessed from
a relative one.

## Routing: inline, subagent, or board

Make the mechanism decision BEFORE you start work. Three options:

- **Inline** — anything a few tool calls could settle. The work is
  cheaper to do in this turn than to write up and park.
- **Subagent** — medium-sized, self-contained work whose PROCESS is
  long and context-heavy but whose OUTCOME is a report or a bounded
  change: an investigation with a written report, a refactor, a code
  review, a UX review. The value is that the exploration burns the
  subagent's context window, not yours.
- **Board** — durable, multi-iteration work with a lifecycle: it must
  be tracked across sessions, it has dependencies on other work, or
  it must go through a feature's worktree and review pipeline.

Subagent runs are durable — they persist and survive a restart — so
durability is NOT what separates them from board goals. The subagent
also has no board write tools (board access is read-only): anything
that must create or update board state belongs on the board
mechanism, full stop.

The wrong choice costs in both directions: doing inline work as a
subagent pays the write-up and the park for nothing; putting
board-shaped work in a subagent produces an untracked one-off that no
one can resume or sequence.

## The brief formula

The brief is the COMPLETE task description the subagent reads — like
a system prompt, because above the `## Task` heading it becomes one.
Three constraints drive everything else, because they are the failure
modes:

- The subagent **cannot ask questions** and sees **nothing** of the
  conversation that is not in the brief. A guessed intent is the main
  failure mode: leave nothing implied.
- **Distil, do not paste.** The brief carries what the subagent needs,
  not the transcript. Forward the decisions and facts a fresh reader
  would otherwise have to guess.
- The **`## Task` heading** splits the brief: everything above it is
  standing context that lands in the subagent's system prompt; the
  heading line is dropped and everything below it is the subagent's
  first user message. A brief with no `## Task` heading is all task —
  nothing is dropped. The subagent's system prompt also gets the
  standard workspace guidance (the project's AGENTS.md and friends),
  so project conventions do not need restating in the brief.

A brief has six parts, in this order. Parts 1–2 are mandatory; the
rest are included when they carry information.

### 1. Objective — what "done" means

One or two sentences describing the **verifiable end state**: a report
that answers the question, a change with the new behavior. Write it so
the subagent could tell whether it achieved it.

> Bad: "Look into the settings page."
> Good: "A written diagnosis of why the settings form flickers on
> save, naming the root cause with file/line evidence."

### 2. Current state — where things live

The concrete files, modules, and behaviors involved, distilled from
actual inspection — not guessed. Name the paths and the entry points;
this collapses the subagent's exploration phase. Include the *shape*
of the problem only if you have actually diagnosed it; otherwise
write "diagnose first" instead of encoding a guessed cause.

### 3. What to do (and not do)

The work itself, as concrete items where possible, plus **scope
boundaries**. A subagent expands scope unless fenced in: "do NOT
change code, only report" or "touch only the two files named above"
are as important as the "what".

### 4. Constraints and verification

The bar the subagent must clear: which tests to run (or that none
apply), which commands prove the end state, any project rules the
change must honor beyond the standard guidance.

### 5. Report expectations

Say what you expect in each `subagent_report` field: `summary`
(required — what was done), `status`, `files_touched`,
`test_results`, `open_questions`. The digest the parent receives
carries those fields plus a short transcript tail — the report IS the
deliverable, so "report the diagnosis in `summary`" makes the
deliverable unambiguous.

### 6. Forwarded context

Distilled conversation context the subagent cannot infer: decisions
already made, options already rejected, the symptom as actually
observed. A paragraph, not a paste.

## What comes back

The parent receives a digest per run: terminal status, run id,
iteration count, any error, the report fields, and a bounded tail of
the transcript. Treat `open_questions` and `test_results` as the
verification surface: answer or resolve open questions yourself (or
re-spawn with the answers in a new brief), and actually check the
claim against `files_touched` before acting on a change. The full
transcript is readable per run id if the digest is not enough.

## Anti-patterns

- **Vague objectives** — "look at X and see what you think" has no
  end state the subagent can promise against.
- **Unbounded scope** — no scope boundaries means the subagent
  expands the change. Fence every brief.
- **Delegating what was cheaper inline** — a three-call lookup does
  not justify a write-up and a park.
- **Encoding a diagnosis you have not made** — if you haven't looked,
  write "diagnose first", not a fix for a guessed cause.
- **A brief that restates the whole conversation** — distil; the
  subagent needs the facts, not the history.
- **Ignoring the report channel** — `open_questions` and
  `test_results` are how the subagent talks back when it cannot ask;
  say what you will do with them, and actually read them.

## Reference example

The shape a well-scoped brief takes (condensed):

```markdown
Investigate why the settings page visibly flickers when the Save
button is clicked. Observed in the last session: the form re-renders
twice and the scroll position jumps. A re-render race between the
save response handler and the settings-changed refresh is suspected
but unconfirmed.

## Task

Diagnose the cause and write it up — do NOT change code.

1. Trace the save flow from the Save button handler in
   `static/js/settings.js` through the server endpoint.
2. Confirm or refute the re-render race hypothesis with concrete
   evidence (line numbers, call order).
3. Report the root cause and the minimal fix you would propose —
   describe it, do not implement it.

Constraints: read-only investigation; no edits, no board writes.

Report expectations: `summary` carries the diagnosis;
`test_results` notes that no tests were run (no code changed);
`open_questions` lists anything the fix would need a decision on.
```