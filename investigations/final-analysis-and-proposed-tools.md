# Final analysis: tool-usage findings and proposed tools for the RALF loop

This document consolidates the findings from the four analysed RALF runs and
proposes concrete tools to make tool calls in the RALF loop more efficient.

Source documents:
* `run-analysis-20261207-193837-and-204303.md` (RalphMan build; runaway CSS loop)
* `run-analysis-20261207-181619-and-212117.md` (bootstrap; investigation run)

## 1. What the four runs show

| Run | Shape | Calls | Outcome |
|-----|-------|-------|---------|
| 181619 (bootstrap) | orient -> act -> record | 4 | complete, ideal |
| 193837 (build RalphMan) | batched build + smoke tests | 25 | complete, efficient |
| 204303 (CSS edits) | 178 one-rule-per-call appends | 208 | hit step cap, no completion |
| 212117 (investigation) | 13 one-slice-per-query re-reads | 31 | no_action, no commit |

Recurring patterns:

1. **100% of calls are composite `run_command` invocations.** The tool has
   no structure: intent, files touched, and verification are all buried in
   free-form shell text.
2. **Batching is the difference between efficient and degenerate runs.**
   The two efficient runs bundle 2-5 operations per call and fold
   verification into the action (`git commit && git log -1`). The two
   degenerate runs stop batching and emit one trivially different call per
   step.
3. **File manipulation is the most expensive category**: heredoc chunking
   and truncation repair (193837), one-rule-per-call appends (204303),
   one-slice-per-call re-reads (212117). All stem from the absence of
   first-class file tools.
4. **Lexical duplicate detection misses semantic repetition.** The loop
   breaker compares exact command text; runs 204303 and 212117 both defeat
   it by varying text while keeping intent identical. In 212117 it only
   fired on the 3rd *byte-identical* script, after 12 near-duplicates.
5. **Large outputs trigger re-query spirals.** A 37 KB result in 212117 was
   followed by 13 calls re-reading slices of the same file.
6. **Orientation repeats every run/iteration** (`ls && git status && git
   log && cat PROGRESS.md`), and knowledge does not persist between
   iterations except through files.

## 2. Proposed tools

### 2.1 `read_file`
*Parameters*: `path`, optional `start_line`, `end_line`, optional `max_bytes`.
*Replaces*: `cat file`, `head`/`tail`, and the "re-open and print one more
slice" pattern.
*Benefits*: bounded output by construction (the tool truncates and reports
the truncation, so the model knows to page); no shell quoting issues; the
loop can log path + range as structured metadata for duplicate detection.

### 2.2 `write_file`
*Parameters*: `path`, `content`, `mode` (`create` | `append`).
*Replaces*: heredoc writes and chunked appends.
*Benefits*: no truncation risk from shell heredocs; the harness can verify
the write (byte count, syntax check hook) in the same round trip; large
files can be written in one call instead of six.

### 2.3 `edit_file`
*Parameters*: `path`, `edits` (list of `{find, replace}` pairs, applied in
order, each must match exactly once).
*Replaces*: embedded Python `str.replace` scripts and one-rule-per-call
appends.
*Benefits*: multiple hunks in one call (the efficient phase of run 204303
did exactly this manually); exact-match semantics give a clear failure
signal instead of silent mis-edits; structured metadata makes semantic
duplicate detection trivial.

### 2.4 `batch`
*Parameters*: `commands` (list of `{label, command}`), optional
`stop_on_error`.
*Replaces*: ad-hoc `&&`/`;` chaining and parallel single-purpose calls.
*Benefits*: formalises the composite-call pattern that already dominates;
per-command labelled results make failure diagnosis possible (run 193837
step 6's composite syntax-check failure cost an extra repair step because
the failure was buried in the chain); independent commands can run without
waiting on each other.

### 2.5 `workspace_status`
*Parameters*: none (or `include_progress: bool`).
*Returns*: `ls`, `git status`, `git log --oneline -10`, and `PROGRESS.md`
in one structured result.
*Replaces*: the orientation calls that open every run and every iteration.
*Benefits*: one cheap call instead of 2-3 composite calls; guarantees the
model sees PROGRESS.md, which reduces the "iteration 2 re-orients from
scratch" waste seen in run 212117.

### 2.6 `run_tests`
*Parameters*: optional `pattern`.
*Behaviour*: discover the project's test entry point (`test_*.py`,
`ralphman/tests/run-all.js`, `package.json` scripts) and run it, returning
a structured pass/fail summary.
*Replaces*: improvised `python -m unittest`, `node -e`, `ast.parse` checks.
*Benefits*: standardises verification; the loop can require a green
`run_tests` before accepting a completion promise.

### 2.7 Semantic duplicate detection (loop-breaker upgrade)
Not a new tool, but a change to how `run_command` is guarded:
* Normalise each command to an **intent signature**: primary file(s)
  touched + operation kind (read/write/append/test/commit/other), derived
  from structured tools when available and from shell parsing otherwise.
* Count repeats per signature, not per exact text. Warn at 2, block at 3,
  stuck at 4 - the existing ladder, but keyed on intent.
* This would have caught run 204303's 178 "append one CSS rule" calls at
  call ~5 instead of never, and run 212117's slice re-reads at call ~5
  instead of step 27.

## 3. Expected impact

* **Fewer calls per unit of work**: file-heavy phases collapse from N
  calls to 1 (write_file/edit_file/batch); orientation collapses from 2-3
  calls to 1 (workspace_status).
* **Earlier loop breaking**: intent-signature detection turns 178-call
  runaway runs into ~5-call interruptions with a reflection message.
* **Better failure diagnosis**: `batch` labels and `edit_file` exact-match
  errors replace buried composite failures.
* **Bounded context growth**: `read_file` truncation prevents 37 KB dumps
  and the re-query spirals they cause.

## 4. Suggested implementation order

1. `read_file` + `write_file` (biggest win, simplest semantics).
2. Intent-signature duplicate detection (prevents the worst failure mode).
3. `edit_file` (multi-hunk edits).
4. `workspace_status` and `batch` (convenience/structure).
5. `run_tests` (standardised verification).
