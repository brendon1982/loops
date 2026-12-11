#!/usr/bin/env python3
"""Versioned schema migrations for the chat storage databases.

All DDL for the chat databases lives here, as migrations registered in
the :mod:`migrations` registry:

* ``"chats"`` — the catalogue database (``data/chats.db``);
* ``"chat-messages"`` — the per-chat message database
  (``data/chats/chat-<id>.db``).

Conventions
-----------

* Never edit a shipped migration: a schema change is a new migration
  appended below (bump the version, add the function, add it to the
  schema's list).
* Migration bodies use ``CREATE TABLE IF NOT EXISTS`` so that databases
  created by the old ``CREATE TABLE IF NOT EXISTS`` bootstrap code
  (which left ``user_version`` at 0) are stamped by migration 0001 with
  no schema change — for databases whose schema already matches, the
  migration is a no-op schema-wise.
* Fresh databases run all migrations from 0; there is no separate schema
  snapshot.
"""

from __future__ import annotations

try:
    from . import registry as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import registry as migrations


@migrations.migration(1, "create chats catalogue table")
def _create_chats_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS chats (
               id TEXT PRIMARY KEY,
               title TEXT NOT NULL,
               created REAL NOT NULL,
               updated REAL NOT NULL
           )"""
    )


@migrations.migration(2, "add classified flag to chats catalogue")
def _add_classified_column(conn):
    # The once-per-chat auto-classifier guard (goal 2): a DB column (not
    # an in-memory set) so the guarantee survives restarts and concurrent
    # workers cannot double-classify. Existing rows are backfilled with 0
    # (not yet classified) by the DEFAULT.
    migrations.add_column(conn, "chats", "classified",
                          "INTEGER NOT NULL DEFAULT 0")


@migrations.migration(1, "create messages table")
def _create_messages_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS messages (
               seq INTEGER PRIMARY KEY AUTOINCREMENT,
               role TEXT NOT NULL,
               content TEXT NOT NULL DEFAULT '',
               tool_calls TEXT,
               tool_call_id TEXT,
               created REAL NOT NULL
           )"""
    )


@migrations.migration(2, "add usage column to messages table")
def _add_usage_column(conn):
    # Goal 47: persist the token usage (prompt/completion/total counts)
    # reported by the model on each assistant message, so the history
    # carries a point-in-time series of context sizes. Nullable JSON
    # text: messages without usage (user/tool turns, older assistant
    # messages) keep NULL.
    migrations.add_column(conn, "messages", "usage", "TEXT")


#: The catalogue database schema (``data/chats.db``).
CHATS_SCHEMA = migrations.Schema("chats", [_create_chats_table,
                                           _add_classified_column])

#: The per-chat message database schema (``data/chats/chat-<id>.db``).
CHAT_MESSAGES_SCHEMA = migrations.Schema(
    "chat-messages", [_create_messages_table, _add_usage_column])

migrations.register(CHATS_SCHEMA)
migrations.register(CHAT_MESSAGES_SCHEMA)
