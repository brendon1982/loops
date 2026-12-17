#!/usr/bin/env python3
"""Shared plumbing for the chat storage package.

Holds the module-level constants (:data:`DATA_DIR`, :data:`CATALOGUE_DB`),
the per-chat database path helper (:func:`chat_db_path`), the error types
(:class:`ChatNotFoundError`, :class:`ChatStoreClosedError`), and the
row-to-dict converters (:func:`_message_from_row`,
:func:`_compaction_from_row`) used by :mod:`ralphman.chats.store`.

Two SQLite databases are used:

* a central catalogue database (``data/chats.db``) listing every chat
  (id, title, created/updated timestamps);
* one database per chat (``data/chats/chat-<id>.db``) holding that
  chat's messages.

All access goes through the :class:`~ralphman.chats.store.ChatStore`
abstraction so the storage engine can be swapped out later (e.g. a
different database or a remote service) without touching the server or
the UI.
"""

from __future__ import annotations

import json
import os
import sqlite3

try:
    from ralphman.migrations import chat_migrations
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # ``chat_migrations`` lives in the migrations package, not directly on
    # sys.path, so import the package (which aliases the schema modules
    # under their bare names) and pull the module out of it.
    import migrations
    chat_migrations = migrations.chat_migrations

try:
    from tools import sqlite_conn
except ImportError:  # running with ralphman/ itself on sys.path (server)
    # The workspace root is not on sys.path in server mode; add it so
    # ``tools`` (which must stay importable without ralphman/) resolves.
    import sys as _sys
    # ``chats/`` is one level deeper than the former single module, so the
    # workspace root is three levels up from this file.
    _sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))))
    from tools import sqlite_conn

__all__ = [
    "CATALOGUE_DB",
    "DATA_DIR",
    "ChatNotFoundError",
    "ChatStoreClosedError",
    "chat_db_path",
    "chat_migrations",
    "sqlite_conn",
]

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "data")
CATALOGUE_DB = os.path.join(DATA_DIR, "chats.db")

def chat_db_path(chat_id: str, directory: str = None) -> str:
    """Return the per-chat database path for a chat id.

    Per-chat databases live in a ``chats`` subfolder of the data folder.
    """
    directory = directory or os.path.join(DATA_DIR, "chats")
    return os.path.join(directory, "chat-%s.db" % chat_id)


class ChatNotFoundError(Exception):
    """Raised when a chat id does not exist in the catalogue."""


class ChatStoreClosedError(Exception):
    """Raised when the store is used after :meth:`ChatStore.close`.

    Shutdown drains the chat turn workers with a bounded wait; if a
    worker is still alive when ``close()`` runs, its next write must fail
    with this clear error instead of hitting a closed SQLite database
    ("Cannot operate on a closed database") or corrupting state. The
    turn worker catches it and logs.
    """

def _compaction_from_row(row: sqlite3.Row) -> dict:
    """Convert a ``compactions`` row into the public record dict.

    ``tool_call_ids`` is stored as JSON text; a corrupt value degrades to
    an empty list (same defensive posture as ``_message_from_row``'s
    ``tool_calls`` handling).
    """
    try:
        ids = json.loads(row["tool_call_ids"])
    except (ValueError, TypeError):
        ids = []
    if not isinstance(ids, list):
        ids = []
    return {
        "id": row["id"],
        "tool_call_ids": ids,
        "summary": row["summary"],
        "created": row["created"],
    }


def _message_from_row(row: sqlite3.Row) -> dict:
    message = {
        "seq": row["seq"],
        "role": row["role"],
        "content": row["content"],
        "created": row["created"],
    }
    if row["tool_calls"]:
        try:
            message["tool_calls"] = json.loads(row["tool_calls"])
        except ValueError:
            message["tool_calls"] = []
    if row["tool_call_id"]:
        message["tool_call_id"] = row["tool_call_id"]
    # The token usage dict when the column carries one; the key
    # is absent otherwise (null column, or a row from a database that
    # predates the migration — the migration guarantees the column on
    # every migrated database, but the lookup stays defensive).
    try:
        usage = row["usage"]
    except (IndexError, KeyError):
        usage = None
    if usage:
        try:
            message["usage"] = json.loads(usage)
        except ValueError:
            message["usage"] = None
    # The attachment list (name/mime/base64 data dicts) when the column
    # carries one; the key is absent otherwise (null column, or a row
    # from a database that predates the migration — same defensive
    # posture as the usage lookup above).
    try:
        attachments = row["attachments"]
    except (IndexError, KeyError):
        attachments = None
    if attachments:
        try:
            message["attachments"] = json.loads(attachments)
        except ValueError:
            message["attachments"] = None
    return message
