#!/usr/bin/env python3
"""Shared helpers for the chat storage test modules.

Split out of the former ``test_chats.py`` (goal: split by area, mirroring
the ``ralphman/chats/`` package layout: base, store, messages,
compactions). The modules import the re-exported names below so each
test file stays self-contained.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from tools.support.test_db import inspect_connect, journal_mode_of  # noqa: E402,F401

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

# Import the migrations package the same way chats.py does, so both refer
# to the same module object (and the same schema registry). Importing the
# package also imports chat_migrations, registering its schemas.
try:
    from ralphman import migrations
except ImportError:  # running with ralphman/ itself on sys.path
    import migrations

from ralphman.migrations import chat_migrations  # noqa: E402,F401  (registers the schemas)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from db_template import ChatTemplateMixin  # noqa: E402,F401
from ralphman.chats import (  # noqa: E402,F401
    CHAT_STATUSES,
    ChatNotFoundError,
    ChatStore,
    chat_db_path,
)

get_schema = migrations.get_schema

# The DDL the old bootstrap code used (CREATE TABLE IF NOT EXISTS), kept
# here verbatim so the old-code-database tests can reproduce a database
# exactly as the pre-migration code would have created it.
OLD_CATALOGUE_DDL = """CREATE TABLE IF NOT EXISTS chats (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL
)"""

OLD_MESSAGES_DDL = """CREATE TABLE IF NOT EXISTS messages (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    tool_calls TEXT,
    tool_call_id TEXT,
    created REAL NOT NULL
)"""


def _table_ddl(conn, table):
    """Return the stored CREATE statement for ``table`` from sqlite_master."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (table,),
    ).fetchone()
    return row[0] if row else None


def remove_db_files(path):
    """Delete a database file and any WAL/SHM sidecars."""
    for candidate in (path, path + "-wal", path + "-shm"):
        try:
            os.remove(candidate)
        except FileNotFoundError:
            pass
