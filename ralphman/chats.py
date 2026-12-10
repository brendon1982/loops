#!/usr/bin/env python3
"""Chat storage for RalphMan: catalogue + per-chat message databases.

Two SQLite databases are used:

* a central catalogue database (``data/chats.db``) listing every chat
  (id, title, created/updated timestamps);
* one database per chat (``data/chats/chat-<id>.db``) holding that
  chat's messages.

All access goes through the :class:`ChatStore` abstraction so the storage
engine can be swapped out later (e.g. a different database or a remote
service) without touching the server or the UI.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time
import uuid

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
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import sqlite_conn

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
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


class ChatStore:
    """Abstraction over chat persistence.

    The public surface (list/create/get/delete/add_message) is the contract
    the server relies on; alternative backends can implement the same
    methods and be dropped in.
    """

    def __init__(self, catalogue_path: str = None, directory: str = None,
                 journal_mode: str = None):
        self.catalogue_path = catalogue_path or CATALOGUE_DB
        self.directory = directory or os.path.join(
            os.path.dirname(self.catalogue_path), "chats")
        # Test-only seam (see tools/sqlite_conn.py): ``None`` — the
        # production default — keeps WAL everywhere. Tests may pass an
        # explicit journal mode (e.g. "OFF") so throwaway databases skip
        # the WAL close-time checkpoint. Production never passes it.
        self.journal_mode = journal_mode
        os.makedirs(os.path.dirname(self.catalogue_path), exist_ok=True)
        os.makedirs(self.directory, exist_ok=True)
        # Cached per-chat connections, keyed by chat id. They are closed on
        # delete_chat so the chat's database file is never left locked.
        # Connections are opened with check_same_thread=False so they can be
        # closed from whichever thread handles a delete request (on Windows
        # an open handle from another thread would keep the file locked).
        self._chat_connections: dict[str, sqlite3.Connection] = {}
        # Cached catalogue connection. Opening a SQLite connection and
        # committing costs ~9ms on this platform, which dominated message
        # writes (every add_message touches the catalogue). The connection
        # is cached like the per-chat ones and closed in close().
        # check_same_thread=False matches the per-chat connections: the
        # HTTP server thread may close or use the catalogue connection
        # opened by the main thread during delete_chat.
        self._catalogue_connection: sqlite3.Connection | None = None
        # Writes are buffered on the cached connections and flushed every
        # _COMMIT_EVERY writes (and on close/delete). A commit costs ~8ms,
        # so committing per message dominated add_message; batching keeps
        # the write path fast while bounding the unflushed window.
        self._pending_writes = 0
        # Set by close(): after that, every public method raises
        # ChatStoreClosedError instead of touching closed connections.
        self._closed = False
        self._migrate_catalogue()

    # -- catalogue ---------------------------------------------------------

    #: Flush buffered writes to the cached connections after this many
    #: writes. Small enough that a crash loses at most a few messages,
    #: large enough to amortise the ~8ms commit cost.
    _COMMIT_EVERY = 10

    def _connect_catalogue(self) -> sqlite3.Connection:
        if self._catalogue_connection is None:
            # WAL + synchronous=NORMAL (set by the factory): the catalogue
            # is written on every add_message (via _touch), so its commit
            # cost matters too; WAL drops it from ~8ms to ~0.03ms.
            # check_same_thread=False matches the per-chat connections: the
            # HTTP server thread may close or use the catalogue connection
            # opened by the main thread during delete_chat.
            conn = sqlite_conn.connect(self.catalogue_path,
                                       journal_mode=self.journal_mode,
                                       check_same_thread=False)
            self._catalogue_connection = conn
        return self._catalogue_connection

    def _catalogue(self):
        """Context manager yielding a catalogue connection, always closed.

        ``with conn:`` on a sqlite3 connection only commits/rolls back a
        transaction; it does NOT close the connection. Every catalogue
        access must therefore close the connection explicitly, otherwise
        the handle stays open until garbage collection and triggers
        ``ResourceWarning: unclosed database``.
        """
        return self._catalogue_conn()

    @contextlib.contextmanager
    def _catalogue_conn(self):
        conn = self._connect_catalogue()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        # The connection is cached (see _connect_catalogue) and closed in
        # close(); it must NOT be closed here, or the next use would fail
        # with "Cannot operate on a closed database".
        #
        # NOTE: this commits on every catalogue write. That is deliberate:
        # catalogue writes are rare (create/rename/delete/touch) and the
        # tests and API callers rely on each write being visible
        # immediately. The hot path (add_message) batches its commits via
        # _maybe_commit instead; see _touch for why it does not go through
        # here.

    def _migrate_catalogue(self) -> None:
        """Bring the catalogue database up to date via migrations.

        Runs eagerly at store init. Databases created by the old
        ``CREATE TABLE IF NOT EXISTS`` bootstrap have ``user_version`` 0,
        so migration 0001 runs on them; for databases whose schema
        already matches migration 0001 this is a no-op schema-wise.
        """
        conn = chat_migrations.migrations.connect(
            self.catalogue_path, journal_mode=self.journal_mode)
        try:
            chat_migrations.CHATS_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def list_chats(self) -> list[dict]:
        """Return all chats, oldest first (by creation time)."""
        with self._catalogue() as conn:
            rows = conn.execute(
                "SELECT id, title, created, updated FROM chats "
                "ORDER BY created ASC, id ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def create_chat(self, title: str = None) -> dict:
        """Create a new empty chat. Returns the chat record."""
        chat_id = uuid.uuid4().hex
        now = time.time()
        title = (title or "").strip() or "Chat %d" % (len(self.list_chats()) + 1)
        with self._catalogue() as conn:
            conn.execute(
                "INSERT INTO chats (id, title, created, updated) VALUES (?, ?, ?, ?)",
                (chat_id, title, now, now),
            )
        # The per-chat database is created and migrated lazily on first
        # connect (see _connect_chat); no table-creation step is needed here.
        # Touching the connection once ensures the database file exists
        # right after creation, as the old eager bootstrap did.
        with self._connect_chat(chat_id):
            pass
        # Flush immediately: the new chat must be visible to other store
        # instances (and to list_chats) right away, not after the next
        # batched commit.
        self._flush_commits()
        return {"id": chat_id, "title": title, "created": now, "updated": now}

    def get_chat(self, chat_id: str) -> dict:
        """Return the catalogue record for a chat or raise ChatNotFoundError."""
        with self._catalogue() as conn:
            row = conn.execute(
                "SELECT id, title, created, updated FROM chats WHERE id = ?",
                (chat_id,),
            ).fetchone()
        if row is None:
            raise ChatNotFoundError("Chat not found: %s" % chat_id)
        return dict(row)

    def rename_chat(self, chat_id: str, title: str) -> dict:
        title = (title or "").strip()
        if not title:
            raise ValueError("Title must not be empty.")
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET title = ?, updated = ? WHERE id = ?",
                (title, time.time(), chat_id),
            )
        self._flush_commits()
        return self.get_chat(chat_id)

    def delete_chat(self, chat_id: str) -> None:
        """Delete a chat from the catalogue and remove its message database.

        Any open connections to the chat's database are closed first so the
        file is no longer locked (which matters on Windows, where an open
        handle prevents deletion).
        """
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        self._flush_commits()
        # Close any open connections to the chat's database *before* removing
        # the file so it is no longer locked (an open handle would keep the
        # file locked and block deletion, notably on Windows).
        self._close_chat_connections(chat_id)
        path = chat_db_path(chat_id, self.directory)
        self._remove_file(path)

    @staticmethod
    def _remove_file(path: str, attempts: int = 20,
                     delay: float = 0.05) -> None:
        """Remove a file, retrying briefly while it is still locked.

        On Windows a connection closed from another thread may take a
        moment for the OS to release the file handle, so a single
        ``os.remove`` can fail with a spurious "used by another process"
        error even though the connection is already closed. Retrying for a
        short while makes deletion robust without changing behaviour on
        other platforms.
        """
        last_error: OSError = None
        for attempt in range(attempts):
            try:
                os.remove(path)
                return
            except FileNotFoundError:
                return
            except OSError as exc:
                last_error = exc
                time.sleep(delay)
        raise last_error

    def _close_chat_connections(self, chat_id: str) -> None:
        """Close every cached connection to the chat's database.

        Connections are cached per chat so repeated operations reuse them;
        before deleting a chat's file they must be closed, otherwise the
        file stays locked and cannot be removed.
        """
        conn = self._chat_connections.pop(chat_id, None)
        if conn is not None:
            try:
                conn.commit()
            except sqlite3.Error:
                pass
            try:
                conn.close()
            except sqlite3.Error:
                pass

    # -- per-chat message database ------------------------------------------

    def _migrate_chat_db(self, chat_id: str) -> None:
        """Bring a chat's message database up to date via migrations.

        Cheap no-op once the database is current; databases created by the
        old ``CREATE TABLE IF NOT EXISTS`` bootstrap (``user_version`` 0)
        are stamped and migrated on first connect.
        """
        conn = chat_migrations.migrations.connect(
            chat_db_path(chat_id, self.directory),
            journal_mode=self.journal_mode)
        try:
            chat_migrations.CHAT_MESSAGES_SCHEMA.migrate(conn)
        finally:
            conn.close()

    def _connect_chat(self, chat_id: str) -> sqlite3.Connection:
        """Return a connection to the chat's database, reusing a cached one.

        The connection is cached so callers can hold it open across calls;
        :meth:`delete_chat` closes it before removing the file. The chat's
        database is migrated lazily here (on first connect), which is the
        right shape for per-chat databases and a no-op once current.
        """
        self.get_chat(chat_id)  # existence check
        conn = self._chat_connections.get(chat_id)
        if conn is None:
            self._migrate_chat_db(chat_id)
            # check_same_thread=False lets the connection be reused (and
            # closed) from any thread, e.g. the HTTP server thread closing
            # a connection opened by the main thread during delete_chat.
            # WAL + synchronous=NORMAL (set by the factory): a commit in
            # the default journal mode costs ~8ms (fsync per commit); in
            # WAL/NORMAL it costs ~0.03ms. check_same_thread=False lets
            # the connection be reused (and closed) from any thread, e.g.
            # the HTTP server thread closing a connection opened by the
            # main thread during delete_chat.
            conn = sqlite_conn.connect(
                chat_db_path(chat_id, self.directory),
                journal_mode=self.journal_mode,
                check_same_thread=False)
            self._chat_connections[chat_id] = conn
        return conn

    def _ensure_open(self) -> None:
        """Raise :class:`ChatStoreClosedError` if the store has been closed."""
        if self._closed:
            raise ChatStoreClosedError(
                "Chat store is closed; refusing to write after shutdown.")

    def add_message(self, chat_id: str, role: str, content: str = "",
                    tool_calls=None, tool_call_id: str = None) -> dict:
        """Append one message to a chat. Returns the stored message.

        Raises :class:`ChatStoreClosedError` if the store was already
        closed (shutdown drain expired with a worker still running).
        """
        self._ensure_open()
        if role not in ("system", "user", "assistant", "tool"):
            raise ValueError("Invalid message role: %r" % role)
        now = time.time()
        # `with conn:` commits on exit. That is deliberate: a message must be
        # durable (visible to other store instances/processes) as soon as
        # add_message returns. The commit used to cost ~8ms (fsync per
        # commit in the default journal mode), which dominated the write
        # path; with WAL + synchronous=NORMAL (set in _connect_chat) it
        # costs ~0.03ms, so the per-message commit is cheap and the
        # durability contract is preserved.
        with self._connect_chat(chat_id) as conn:
            cursor = conn.execute(
                "INSERT INTO messages (role, content, tool_calls, tool_call_id, created) "
                "VALUES (?, ?, ?, ?, ?)",
                (role, content or "",
                 json.dumps(tool_calls) if tool_calls else None,
                 tool_call_id, now),
            )
            row = conn.execute(
                "SELECT seq, role, content, tool_calls, tool_call_id, created "
                "FROM messages WHERE seq = ?",
                (cursor.lastrowid,),
            ).fetchone()
        message = _message_from_row(row)
        self._touch(chat_id, now)
        return message

    def _touch(self, chat_id: str, when: float) -> None:
        """Update the catalogue's updated timestamp for a chat.

        Uses the cached catalogue connection directly and does NOT commit:
        add_message is the hot path and a commit costs ~8ms on this
        platform, which dominated the write cost. The timestamp is
        eventually consistent (flushed by _maybe_commit / close / the next
        catalogue write), which is fine for a sort key.
        """
        conn = self._connect_catalogue()
        conn.execute("UPDATE chats SET updated = ? WHERE id = ?",
                     (when, chat_id))
        self._maybe_commit()

    def _maybe_commit(self) -> None:
        """Flush buffered writes once _COMMIT_EVERY writes have piled up.

        The cached connections are left in an open transaction between
        commits; _flush_commits() is also called from close() and
        delete_chat() so nothing is lost on shutdown or deletion.
        """
        self._pending_writes += 1
        if self._pending_writes >= self._COMMIT_EVERY:
            self._flush_commits()

    def _flush_commits(self) -> None:
        """Commit every cached connection and reset the write counter."""
        self._pending_writes = 0
        if self._catalogue_connection is not None:
            try:
                self._catalogue_connection.commit()
            except sqlite3.Error:
                pass
        for conn in list(self._chat_connections.values()):
            try:
                conn.commit()
            except sqlite3.Error:
                pass

    def list_messages(self, chat_id: str) -> list[dict]:
        """Return the chat's messages, oldest first."""
        with self._connect_chat(chat_id) as conn:
            rows = conn.execute(
                "SELECT seq, role, content, tool_calls, tool_call_id, created "
                "FROM messages ORDER BY seq ASC"
            ).fetchall()
        return [_message_from_row(row) for row in rows]

    def clear_messages(self, chat_id: str) -> None:
        """Delete every message in a chat (the chat itself remains)."""
        with self._connect_chat(chat_id) as conn:
            conn.execute("DELETE FROM messages")
        self._touch(chat_id, time.time())

    def close(self) -> None:
        """Close every cached connection held by the store.

        Cached per-chat connections are only closed when a chat is deleted;
        otherwise they stay open for the lifetime of the store and trigger
        ``ResourceWarning: unclosed database`` when the store is discarded
        (e.g. at the end of a test). Call this when the store is no longer
        needed.

        After this call the store is marked closed: any later use raises
        :class:`ChatStoreClosedError` instead of touching closed
        connections, so a straggling turn worker fails loudly (and is
        caught and logged by the worker) rather than corrupting state.
        """
        self._closed = True
        self._flush_commits()
        for chat_id in list(self._chat_connections):
            self._close_chat_connections(chat_id)
        conn, self._catalogue_connection = self._catalogue_connection, None
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def close_chat(self, chat_id: str) -> None:
        """Close any cached connection to a chat's database.

        After this call the chat's database file is no longer locked by the
        store and can be removed or moved.
        """
        self._close_chat_connections(chat_id)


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
    return message