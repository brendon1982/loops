# Goal: SQLite migrations — convert existing chat schemas to migrations

Migrate `ralphman/chats.py` from `CREATE TABLE IF NOT EXISTS` bootstrap
to the migrations utility (goals 001 and 002), so all schema changes in
RalphMan go through versioned, transactional migrations.

## Problem

`ralphman/chats.py` creates its two tables with
`CREATE TABLE IF NOT EXISTS`:

- `_init_catalogue()` — the `chats` table in `data/chats.db`, called
  once from `ChatStore.__init__`.
- `_init_chat_db(chat_id)` — the `messages` table in
  `data/chats/chat-<id>.db`, called from `create_chat()` and on every
  `_connect_chat()`.

This means existing databases are silently stale after any schema
change, and there is no version stamp. Now that the utility exists, the
existing schemas should become its first migrations.

## Fix

1. **Define two schemas** in the registry:
   - `"chats"` — the catalogue database. Migration 0001 creates the
     `chats` table exactly as it is defined today.
   - `"chat-messages"` — the per-chat message database. Migration 0001
     creates the `messages` table exactly as it is defined today.

2. **`ChatStore` integration**:
   - Replace `_init_catalogue()` with a call to the `"chats"` schema's
     `migrate()` on a catalogue connection (eager, at store init).
   - Replace the `_init_chat_db()` call inside `_connect_chat()` with
     the `"chat-messages"` schema's `migrate()` on that connection.
     Keep the existing lazy pattern (migrate on connect) — it is the
     right shape for per-chat databases and becomes a cheap no-op once
     current. `_init_chat_db()` can then be removed or reduced to a
     migrate call.
   - `create_chat()` no longer needs its own table-creation step; the
     first connect migrates.

3. **Behaviour preservation**: the schema produced by running migration
   0001 must be byte-identical (modulo `sqlite_master` ordering) to
   what `CREATE TABLE IF NOT EXISTS` produces today. Existing
   databases created by the old code have `user_version = 0`, so they
   will be stamped and migrated on first connect — for databases that
   already match migration 0001 this is a no-op schema-wise.

4. **Tests**:
   - Update `ralphman/tests/test_chats.py` if any test asserts on
     bootstrap behaviour.
   - Add a test that a database created by the *old* code path (plain
     `CREATE TABLE IF NOT EXISTS` with the current DDL, `user_version`
     0) is correctly recognised and migrated by the new code, with no
     schema change and no data loss.
   - Add a test that a fresh `ChatStore` produces databases at the
     latest version.

## Acceptance criteria

- No `CREATE TABLE` statements remain in `chats.py`; all DDL lives in
  migration definitions.
- Existing chat databases open, read, and write correctly after the
  change (covered by the old-code-database test above).
- The catalogue is migrated eagerly at store init; per-chat databases
  are migrated lazily on connect.
- The full Python test suite passes (`ralphman/tests` and
  `test_ralph_feeder.py`).