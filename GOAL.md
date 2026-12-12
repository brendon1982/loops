# Goal 14 — Strip the data-dir guardrail tripwire; move the invariant into AGENTS.md

## Problem

`ralphman/tests/test_data_dir_guardrail.py` is a single-module
tripwire: it snapshots the real `ralphman/data/` directory at import
and asserts it is unchanged after the module's own tests run. Under
`run_tests_parallel.py` every test module runs in its own subprocess
(`multiprocessing` spawn, one `unittest` invocation per module), so
the guardrail **never observes other test modules' writes**. It is
structurally incapable of catching the cross-module leak it was
written for (the coordinator `events_log` leak, fixed in goal 13),
and making it suite-wide would require something very complicated
(e.g. a conftest-style hook in every module, or a sequential
single-process run that defeats parallelism).

The guardrail's other two test classes (`PathsSnapshotCoverageTest`,
`SandboxConfigureTest`) are meta-tests on the snapshot helper and the
sandbox fix — useful, but they belong with the helper/fix, not with a
tripwire that doesn't trip.

## Scope

1. **Delete `ralphman/tests/test_data_dir_guardrail.py`** — the
   `DataDirGuardrailTest` tripwire and the whole module. The
   snapshot/restore helper (`paths_snapshot.py`) and the sandbox
   fix in `test_server_configure.py` stay; they are the actual
   mechanisms.
2. **Preserve the two meta-tests if they have value.** Decide
   explicitly: either (a) move `PathsSnapshotCoverageTest` and
   `SandboxConfigureTest` into a module where they fit (e.g. a
   `test_paths_snapshot.py` next to `paths_snapshot.py`, or into
   `test_server_configure.py`), or (b) drop them if the snapshot
   helper and sandbox fix are already covered elsewhere. Record the
   decision in the commit message. Do not silently delete coverage —
   per AGENTS.md, a test may only be removed when its scenario and
   every assertion are provably covered by a named surviving test.
3. **Update `AGENTS.md` under test hygiene** with the invariant the
   guardrail was trying to enforce, as standing guidance instead of
   an unenforced tripwire. Suggested text (adapt to the file's voice):
   - No test may read or write the real `ralphman/data/` directory
     (`chats.db`, `board.db`, `settings.json`, pid/log files). A test
     that leaks into it interferes with the running server (SQLite
     I/O errors, consumer threads killed, events silently lost).
   - Every test base that can trigger a publish must set the default
     event log on **every** `events_log` module object production
     code can bind (top-level `events_log`, the package-qualified
     `ralphman.events_log` twin, and any other alias) — see
     `coordinator_helpers.py` for the pattern.
   - Use the `paths_snapshot` helper (`snapshot_paths` /
     `restore_paths`) and the `journal_mode="OFF"` test seam; never
     call a bare `paths.configure()` without sandboxing `APP_DIR`.
   - The parallel runner isolates modules into separate processes,
     so a single-module tripwire cannot catch cross-module leaks —
     the discipline must live in each test base, not in one guard
     module.
4. **Remove any references** to the guardrail module from
   `run_tests.py`, `run_tests_parallel.py`, CI config, or docs (the
   guardrail was discovered by the normal `test_*.py` glob, so there
   may be no explicit reference — verify).

## Compatibility contract

- No production code changes.
- The snapshot helper (`paths_snapshot.py`) and the sandbox fix in
  `test_server_configure.py` are untouched.
- If the meta-tests are moved (not dropped), they must pass in their
  new home.

## Tests

- Run the full suite before completing (confirm no module imports
  the deleted guardrail).
- If meta-tests are moved, run their new home module.

## Out of scope

- The coordinator `events_log` leak fix (goal 13) — that is the
  root-cause fix; this goal removes the ineffective tripwire and
  records the invariant as guidance.
- The progress-record round work (goals 15-17).

## Dependencies

- Goal 13 (the leak fix) should land first or alongside, so the
  invariant in AGENTS.md reflects a codebase where the known leak is
  closed.

## Loop budget

Target: ~10 iterations / ~50 steps. The deletion is trivial; most of
the budget is the meta-test decision, the AGENTS.md edit, and the
full-suite run.