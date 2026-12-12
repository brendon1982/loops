# Goal: Enforce the file-size guardrail with a test

Add a mechanical guardrail so new oversized Python files fail the test
suite, with the legacy oversized files grandfathered in an explicit
allowlist.

## What to build

1. **A test** (e.g. `ralphman/tests/test_file_size_guardrail.py` — check
   where repo-wide checks live first) that walks all Python files in the
   repo (excluding `__pycache__`, `.venv`, `node_modules`, vendored
   dirs) and fails if any file exceeds 500 lines unless it is in the
   allowlist. Failure message should name the file, its line count, and
   point at AGENTS.md.
2. **Allowlist** — a module-level list in the test file containing the
   currently-oversized files. Generate it by running
   `find . -name "*.py" -not -path "*/__pycache__/*" | xargs wc -l` and
   filtering over 500 lines. Add a comment: allowlist entries must be
   removed as the corresponding split goals land; new entries are not
   allowed.
3. **AGENTS.md note** — if `AGENTS.md` exists (goal 10), add a bullet
   saying the size limit is enforced by this test and the allowlist only
   shrinks.

## Steps

1. Generate the current over-500 list and write the test with the
   allowlist.
2. Run the new test — it must pass.
3. Sanity-check enforcement: temporarily add a dummy 501-line file,
   confirm the test fails, then delete it.
4. Run the full suite; all must pass.
5. Update `PROGRESS.md`, commit, and output `<promise>COMPLETE</promise>`.

## Constraints

- The test must run fast (a simple walk + line count; no imports of the
  code under test).
- Do not add new allowlist entries beyond the current oversized files.