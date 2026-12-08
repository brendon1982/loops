# Goal: Document the SQLite migrations utility for agents and humans

Add the documentation that makes the migrations utility (goals 001–003)
discoverable and self-explanatory. This codebase is run by autonomous
agents: an agent working on a future schema change will not automatically
read `README.md` or module docstrings — it has to open the file it is
editing. Documentation must therefore live where an agent touching schema
code will encounter it.

## Problem

After goals 001–003 land, the conventions of the migrations utility
(linear append-only versioning, never edit a shipped migration, how to
add a new migration, which helpers exist) exist only in the goal files
that created them. Goal files are transient — the feeder moves them into
`GOAL.md` and they are overwritten by the next goal. Nothing durable
tells a future agent:

- that a migrations utility exists and is the only way to change schema;
- that shipped migrations must never be edited (a new migration is the
  fix instead);
- how to add a migration (version numbering, helper functions, required
  tests);
- that fresh databases run all migrations from 0 and there is no schema
  snapshot.

The likely failure mode without documentation: a future agent edits a
shipped migration in place, or hand-rolls DDL outside the utility.

## Fix

Two documentation changes, both small and proportionate:

1. **`ralphman/migrations.py` module docstring** (the highest-value
   location — an agent about to touch schema code opens the module it is
   editing). It must state:
   - the purpose: versioned, transactional SQLite schema migrations;
   - the conventions: linear, forward-only, append-only; never edit a
     shipped migration — fix a bad one with a new migration;
   - how to add a migration: append a new `Migration` with the next
     version number to the relevant `Schema`, use the helper functions
     for schema changes, and add a step-up test;
   - that fresh databases run all migrations from 0 (no snapshot);
   - a one-line pointer to each registered schema and which database
     file it owns.

2. **A short "Schema migrations" section in `ralphman/README.md`**
   (near the Layout section), covering the same ground in prose for
   humans and agents reading the RalphMan docs: where migrations live,
   the append-only rule, how to add one, and how to run the migration
   tests. Keep it under ~20 lines; link to the module docstring rather
   than duplicating detail.

Explicitly out of scope:

- No separate `MIGRATIONS.md` or conventions file — one docstring plus
  one README section is proportionate; more becomes stale documentation
  nobody reads.
- No changes to `PROMPT.md` — project-specific conventions belong in
  code-adjacent docs, not the permanent system prompt.

## Acceptance criteria

- `ralphman/migrations.py`'s module docstring covers every bullet in
  Fix item 1.
- `ralphman/README.md` has a "Schema migrations" section covering the
  same ground, under ~20 lines, consistent with the docstring.
- The documentation matches the code as it actually exists after goals
  001–003 (verify by reading the module, not the goal files).
- No behavioural changes; the full Python test suite passes
  (`ralphman/tests` and `test_ralph_feeder.py`).