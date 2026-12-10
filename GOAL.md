# Goal: Document the parallel test runner in the README

The parallel test runner (goal 01) adds a new way to run the Python
test suites. The README's Tests section still documents only the
sequential `run_tests.py` workflow. Update the project documentation so
a newcomer can discover and use the parallel runner.

## Context — the problem

`README.md` has a **Tests section (~lines 230-259)** that documents:

- the `run_tests.py` entry point and its wrappers (`run_tests.sh`,
  `run_tests.cmd`);
- the CLI flags (`--list`, `--python-only`, `--js-only`, suite-name
  filters, `-v`);
- a table of the six suites (`tests`, `feeder`, `tools`, `ralphman`,
  `loop`, `js`) with how each is discovered.

Goal 01 (`01-parallel-test-runner.md`, now completed) added a parallel
runner that shards Python test modules across worker processes. None of
the goal cards required a documentation update, so the README is stale:
it does not mention the parallel runner, its flags, or when to use it
versus the sequential path.

## What to build

1. **Read the delivered implementation first**: check what goal 01
   actually shipped (the new module/flag names, e.g.
   `run_tests_parallel.py` or `run_tests.py --parallel`, the default
   worker count, and the summary output format) and document *that*,
   not the goal card's suggestions. If the implementation differs from
   the card, the implementation wins.
2. **Update the README Tests section**:
   - Add the parallel invocation alongside the existing examples
     (keep the sequential examples — both paths are supported).
   - Document the worker-count flag/default and any other new flags.
   - Add a sentence on when to use each: parallel for the full suite /
     pre-commit on multi-core machines; sequential when debugging a
     single failing module or when output interleaving matters.
   - Update the suite table or add a note if the parallel runner
     changes how suites are grouped or reported.
3. **Keep the docs honest**: verify every command and flag you document
   by reading the delivered code (and, if safe, running `--help` /
   `--list` — read-only invocations only). Do not document flags that
   do not exist.

## Constraints

- Documentation-only goal: do not change test code, the runners, or
  production code.
- Match the README's existing tone and formatting (the Tests section
  uses fenced command blocks and a markdown table).
- Do not restructure unrelated README sections.

## Tests

- No new automated tests (documentation-only). Instead, self-check:
  every documented command/flag must exist in the delivered code.

## Acceptance criteria

- The README Tests section describes both the sequential and parallel
  ways to run the tests, with accurate flags and examples.
- A reader can run the full Python suite in parallel using only the
  README.
- No code changes outside documentation.
