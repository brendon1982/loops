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
                 journal_mode: str = None, flush_interval: float = None):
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
        # _COMMIT_EVERY writes, after at most _FLUSH_INTERVAL seconds of
        # pending writes (timer thread), and on close/delete. A commit
        # costs ~8ms, so committing per message dominated add_message;
        # batching keeps the write path fast while bounding the unflushed
        # window in both write count and time.
        self._pending_writes = 0
        # Guards _pending_writes and the flush path so the timer thread
        # never races with add_message/_touch on the shared connections.
        self._write_lock = threading.Lock()
        # Guards every statement on the shared catalogue connection
        # (reads, _touch's UPDATE, commits, rollbacks). sqlite3
        # connections are not safe for concurrent use across threads:
        # a commit while another thread has a statement in progress
        # fails with "cannot commit transaction - SQL statements in
        # progress" or "bad parameter or other API misuse". Held only
        # for the short catalogue statements, never across a chat
        # connection's work. Lock order: _write_lock ->
        # _catalogue_write_lock -> _chat_lock -> _chat_conn_lock.
        self._catalogue_lock = threading.Lock()
        # Serialises every use of the cached catalogue connection with
        # the timer's commit. sqlite3 connections are not safe for
        # concurrent use across threads: a commit while another thread
        # has a statement in progress fails with "cannot commit
        # transaction - SQL statements in progress" or "bad parameter or
        # other API misuse". The lock is held only for the short
        # catalogue statements (the _touch UPDATE, the flush commit),
        # never across the per-message commit in add_message.
        self._catalogue_write_lock = threading.Lock()
        # Per-chat locks, created lazily by _chat_lock(). They serialise
        # every use of a chat's cached connection with the timer's flush
        # commit: sqlite3 connections are not safe for concurrent use
        # across threads (a commit while another thread has a statement
        # in progress fails with "cannot commit transaction - SQL
        # statements in progress" or "bad parameter or other API
        # misuse"). Per-chat (not one global lock) so parallel writers
        # to distinct chats stay fully concurrent.
        self._chat_locks: dict[str, threading.Lock] = {}
        # Per-chat write counters, incremented under the chat's lock by
        # add_message and reset by the timer's flush commit. The timer
        # only commits a chat's connection when that chat has writes
        # pending, so an idle chat is never touched mid-statement (the
        # catalogue lock covers the shared catalogue connection).
        self._chat_pending: dict[str, int] = {}
        # Per-chat read locks, created lazily by _chat_read_lock().
        # Readers (list_messages, clear_messages) take them so the
        # timer's flush commit never runs while a read statement is in
        # progress on the same connection (sqlite3 raises "cannot
        # commit transaction - SQL statements in progress" otherwise).
        # Writers use _chat_lock() instead: a reader holding the read
        # lock excludes the timer, and a writer holding the write lock
        # excludes both readers and the timer.
        self._chat_read_locks: dict[str, threading.Lock] = {}
        # Guards the _chat_connections dict itself: _connect_chat may
        # create a connection while the timer's flush iterates the dict,
        # and delete_chat/close pop entries. Held only for the dict
        # lookup/insert (never across statements), and always taken
        # *inside* the per-chat locks so the lock order stays
        # _write_lock -> _catalogue_write_lock -> _chat_lock ->
        # _chat_conn_lock.
        self._chat_conn_lock = threading.Lock()
        # Per-chat statement counters, incremented under the chat's
        # read lock by readers and under the chat's write lock by
        # writers, decremented when the statement finishes. The timer
        # skips a chat whose counter is non-zero: its connection may be
        # mid-statement on another thread, and committing it would fail
        # (and the commit would be a no-op anyway — the statement's own
        # transaction is committed by its owner). This closes the
        # statement-in-progress window that the per-chat locks alone
        # leave open (a reader's `with conn:` commit runs outside its
        # read lock).
        self._chat_busy: dict[str, int] = {}
        # Set by close(): after that, every public method raises
        # ChatStoreClosedError instead of touching closed connections.
        self._closed = False
        # Daemon timer thread: flushes buffered writes after at most
        # _FLUSH_INTERVAL seconds, so a quiet store never leaves the
        # catalogue transaction open indefinitely. Started after the
        # catalogue migration so the store is fully initialised first.
        # ``flush_interval`` is a test seam (short interval in tests);
        # production never passes it and keeps the class default.
        self._flush_interval = (
            self._FLUSH_INTERVAL if flush_interval is None else flush_interval)
        self._flush_timer = threading.Thread(
            target=self._flush_timer_loop, name="chat-store-flush",
            daemon=True)
        self._migrate_catalogue()
        # Start the timer only after the catalogue is migrated, so the
        # store is fully initialised before any thread can touch it.
        self._flush_timer.start()

    # -- catalogue ---------------------------------------------------------

    #: Flush buffered writes to the cached connections after this many
    #: writes. Small enough that a crash loses at most a few messages,
    #: large enough to amortise the ~8ms commit cost.
    _COMMIT_EVERY = 10

    #: Time-based flush bound: buffered writes are committed at most this
    #: many seconds after the first pending write, regardless of write
    #: count. Additive to the count-based _COMMIT_EVERY path.
    _FLUSH_INTERVAL = 1.0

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
        # The lock keeps the timer's flush commit (and other threads'
        # statements) off this shared connection while ours runs; see
        # _catalogue_lock for why.
        with self._catalogue_lock:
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
        """Return all chats in display order (by position, then id).

        The internal ``classified`` flag (the auto-classifier guard, goal
        2) is deliberately not exposed: the catalogue is a UI contract.
        ``position`` (goal 69) is part of that contract: the UI orders
        and reorders chats by it.
        """
        with self._catalogue() as conn:
            rows = conn.execute(
                "SELECT id, title, created, updated, position FROM chats "
                "ORDER BY position ASC, id ASC"
            ).fetchall()
        return [dict(row) for row in rows]

    def create_chat(self, title: str = None) -> dict:
        """Create a new empty chat. Returns the chat record."""
        chat_id = uuid.uuid4().hex
        now = time.time()
        title = (title or "").strip() or "Chat %d" % (len(self.list_chats()) + 1)
        # Append at the end of the list: last position + 1 (same
        # convention as the board's end-of-column append).
        with self._catalogue() as conn:
            row = conn.execute("SELECT MAX(position) FROM chats").fetchone()
            position = (row[0] if row[0] is not None else 0.0) + 1.0
            conn.execute(
                "INSERT INTO chats (id, title, created, updated, position) "
                "VALUES (?, ?, ?, ?, ?)",
                (chat_id, title, now, now, position),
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
        self._flush_now()
        return {"id": chat_id, "title": title, "created": now,
                "updated": now, "position": position}

    def get_chat(self, chat_id: str) -> dict:
        """Return the catalogue record for a chat or raise ChatNotFoundError."""
        with self._catalogue() as conn:
            row = conn.execute(
                "SELECT id, title, created, updated, position FROM chats "
                "WHERE id = ?",
                (chat_id,),
            ).fetchone()
        if row is None:
            raise ChatNotFoundError("Chat not found: %s" % chat_id)
        return dict(row)

    def is_classified(self, chat_id: str) -> bool:
        """Return whether the chat has already been auto-classified.

        Backs the once-per-chat guard of the auto-classifier (goal 2).
        A DB column (not an in-memory set) so the guarantee survives
        restarts and concurrent workers cannot double-classify.
        """
        with self._catalogue() as conn:
            row = conn.execute(
                "SELECT classified FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
        return bool(row and row["classified"])

    def mark_classified(self, chat_id: str) -> None:
        """Set the chat's ``classified`` flag (idempotent).

        Called by the auto-classifier after a successful rename. The
        UPDATE is conditional on the flag being unset, so two racing
        classifiers cannot both claim the chat: the loser's UPDATE
        matches zero rows and :meth:`claim_classification` returns False.
        """
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET classified = 1 WHERE id = ? AND classified = 0",
                (chat_id,),
            )

    def claim_classification(self, chat_id: str) -> bool:
        """Atomically claim the chat for classification. True if claimed.

        Returns False when the chat is already classified (or missing),
        so concurrent workers cannot double-classify: exactly one caller
        wins the conditional UPDATE.
        """
        with self._catalogue() as conn:
            cursor = conn.execute(
                "UPDATE chats SET classified = 1 WHERE id = ? AND classified = 0",
                (chat_id,),
            )
            claimed = cursor.rowcount > 0
        if claimed:
            # The claim must be durable immediately: another process (or
            # a restarted server) must not re-classify the same chat.
            self._flush_now()
        return claimed

    def reorder_chat(self, chat_id: str, position: float) -> dict:
        """Set a chat's position (goal 69), used as-is.

        Mirrors :meth:`BoardStore.reorder`'s ``column=None`` path: the
        position is written verbatim (midpoint-insert semantics live in
        the caller, which picks a value between two neighbours). There
        is no history/log concept for chats, so a pure reorder writes
        nothing but the new position.
        """
        self.get_chat(chat_id)  # existence check
        with self._catalogue() as conn:
            conn.execute(
                "UPDATE chats SET position = ? WHERE id = ?",
                (float(position), chat_id),
            )
        self._flush_now()
        return self.get_chat(chat_id)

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
        self._flush_now()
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
        self._flush_now()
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
        with self._chat_conn_lock:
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
        # The per-chat lock serialises creation with the timer's flush
        # (which iterates the dict under _chat_conn_lock) and with
        # delete_chat/close (which pop entries). Two threads racing on
        # the same chat must not each create a connection: the loser
        # would leave the winner's connection uncached and unclosed.
        with self._chat_lock(chat_id):
            conn = self._chat_connections.get(chat_id)
            if conn is None:
                self._migrate_chat_db(chat_id)
                # check_same_thread=False lets the connection be reused
                # (and closed) from any thread, e.g. the HTTP server
                # thread closing a connection opened by the main thread
                # during delete_chat. WAL + synchronous=NORMAL (set by
                # the factory): a commit in the default journal mode
                # costs ~8ms (fsync per commit); in WAL/NORMAL it costs
                # ~0.03ms.
                conn = sqlite_conn.connect(
                    chat_db_path(chat_id, self.directory),
                    journal_mode=self.journal_mode,
                    check_same_thread=False)
                with self._chat_conn_lock:
                    self._chat_connections[chat_id] = conn
            return conn

    def _chat_busy_count(self, chat_id: str) -> int:
        """Return the in-progress statement count for a chat's connection.

        Same lazy-creation pattern as the per-chat locks (see
        ``_chat_lock``).
        """
        return self._chat_busy.get(chat_id, 0)

    def _chat_read_lock(self, chat_id: str) -> threading.Lock:
        """Return the lock guarding reads on a chat's cached connection.

        See ``_chat_locks`` for the creation rationale (same pattern).
        """
        lock = self._chat_read_locks.get(chat_id)
        if lock is None:
            lock = self._chat_read_locks.setdefault(chat_id,
                                                   threading.Lock())
        return lock

    def _chat_lock(self, chat_id: str) -> threading.Lock:
        """Return the lock guarding a chat's cached connection.

        Created lazily so idle chats cost nothing; the dict is only
        touched from threads that already hold ``_write_lock`` or during
        single-threaded setup, and ``dict.setdefault`` is atomic under
        the GIL, so concurrent creation cannot produce two locks.
        """
        lock = self._chat_locks.get(chat_id)
        if lock is None:
            lock = self._chat_locks.setdefault(chat_id, threading.Lock())
        return lock

    def _ensure_open(self) -> None:
        """Raise :class:`ChatStoreClosedError` if the store has been closed."""
        if self._closed:
            raise ChatStoreClosedError(
                "Chat store is closed; refusing to write after shutdown.")

    def add_message(self, chat_id: str, role: str, content: str = "",
                    tool_calls=None, tool_call_id: str = None,
                    usage: dict = None) -> dict:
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
            # The lock keeps the timer's flush commit off this
            # connection while the INSERT/SELECT and the per-message
            # commit run (see _chat_lock).
            with self._chat_lock(chat_id):
                self._chat_pending[chat_id] = (
                    self._chat_pending.get(chat_id, 0) + 1)
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:  # commits on exit: the per-message durability
                        cursor = conn.execute(
                            "INSERT INTO messages (role, content, tool_calls, tool_call_id, usage, created) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (role, content or "",
                             json.dumps(tool_calls) if tool_calls else None,
                             tool_call_id,
                             json.dumps(usage) if usage else None,
                             now),
                        )
                        row = conn.execute(
                            "SELECT seq, role, content, tool_calls, tool_call_id, usage, created "
                            "FROM messages WHERE seq = ?",
                            (cursor.lastrowid,),
                        ).fetchone()
                finally:
                    self._chat_busy[chat_id] -= 1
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
        with self._catalogue_lock:
            conn.execute("UPDATE chats SET updated = ? WHERE id = ?",
                         (when, chat_id))
        self._maybe_commit()

    def _maybe_commit(self) -> None:
        """Flush buffered writes once _COMMIT_EVERY writes have piled up.

        The cached connections are left in an open transaction between
        commits; _flush_commits() is also called from close(),
        delete_chat(), and the time-based flush timer so nothing is lost
        on shutdown, deletion, or a quiet period.
        """
        with self._write_lock:
            self._pending_writes += 1
            if self._pending_writes >= self._COMMIT_EVERY:
                self._flush_commits()

    def _flush_timer_loop(self) -> None:
        """Timer thread body: flush buffered writes at most every interval.

        Sleeps in short slices so close() can stop the thread promptly;
        the daemon flag means a forgotten store never blocks interpreter
        exit. Only flushes when writes are actually pending, so an idle
        store costs nothing beyond the sleep.
        """
        while not self._closed:
            time.sleep(min(0.05, self._flush_interval))
            if self._closed:
                break
            try:
                with self._write_lock:
                    if self._pending_writes > 0:
                        self._flush_commits()
            except BaseException:
                # A flush must never kill the timer thread (which would
                # silently drop the time bound); swallow and retry next
                # tick. _flush_commits already tolerates sqlite errors.
                pass

    def _flush_commits(self) -> None:
        """Commit every cached connection and reset the write counter.

        Callers must hold ``self._write_lock`` (or be the sole caller,
        e.g. during close()); the lock keeps the timer thread from
        committing while add_message/_touch is mid-write. The catalogue
        commit additionally takes ``_catalogue_write_lock`` so it never
        races an in-flight _touch UPDATE on the shared connection.

        Lock order is strictly ``_write_lock`` -> ``_catalogue_write_lock``
        -> per-chat locks; no path may take them in the opposite order
        (that would deadlock against the timer thread).
        """
        self._pending_writes = 0
        if self._catalogue_connection is not None:
            try:
                with self._catalogue_lock:
                    self._catalogue_connection.commit()
            except sqlite3.Error:
                pass
        with self._chat_conn_lock:
            items = list(self._chat_connections.items())
        for chat_id, conn in items:
            try:
                with self._chat_lock(chat_id):
                    # Only commit chats with pending writes, and never
                    # while a statement is in progress on the
                    # connection (see _chat_busy): committing a
                    # connection with an active statement fails with
                    # "cannot commit transaction - SQL statements in
                    # progress".
                    if (self._chat_pending.get(chat_id)
                            and not self._chat_busy_count(chat_id)):
                        conn.commit()
                        self._chat_pending[chat_id] = 0
            except sqlite3.Error:
                pass

    def list_messages(self, chat_id: str) -> list[dict]:
        """Return the chat's messages, oldest first."""
        with self._connect_chat(chat_id) as conn:
            # The read lock keeps the timer's flush commit off this
            # connection while the SELECT runs (see _chat_read_lock).
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT seq, role, content, tool_calls, tool_call_id, usage, created "
                            "FROM messages ORDER BY seq ASC"
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_message_from_row(row) for row in rows]

    # -- compactions (goal F1) ---------------------------------------------

    def record_compaction(self, chat_id: str, tool_call_ids, summary: str) -> dict:
        """Record one compaction: the stripped tool-call ids plus summary.

        Persists a single row in the chat's ``compactions`` table (one
        row per compaction event, holding the whole id list as JSON).
        Returns the stored record. Raises :class:`ChatNotFoundError` for
        an unknown chat (same convention as every other per-chat method,
        via the existence check in ``_connect_chat``).
        """
        self._ensure_open()
        ids = [str(t) for t in (tool_call_ids or [])]
        now = time.time()
        with self._connect_chat(chat_id) as conn:
            with self._chat_lock(chat_id):
                self._chat_pending[chat_id] = (
                    self._chat_pending.get(chat_id, 0) + 1)
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:  # commits on exit: same durability as add_message
                        cursor = conn.execute(
                            "INSERT INTO compactions (tool_call_ids, summary, created) "
                            "VALUES (?, ?, ?)",
                            (json.dumps(ids), summary or "", now),
                        )
                        row = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions WHERE id = ?",
                            (cursor.lastrowid,),
                        ).fetchone()
                finally:
                    self._chat_busy[chat_id] -= 1
        return _compaction_from_row(row)

    def list_compactions(self, chat_id: str) -> list[dict]:
        """Return the chat's recorded compactions, oldest first.

        Each record carries ``id``, ``tool_call_ids`` (list), ``summary``
        and ``created``. An empty list means no compactions yet. Raises
        :class:`ChatNotFoundError` for an unknown chat (same convention
        as :meth:`list_messages`).
        """
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions ORDER BY id ASC"
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_compaction_from_row(row) for row in rows]

    def clear_messages(self, chat_id: str) -> None:
        """Delete every message in a chat (the chat itself remains)."""
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        conn.execute("DELETE FROM messages")
                finally:
                    self._chat_busy[chat_id] -= 1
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
        # Stop the flush timer first so it cannot commit on connections
        # we are about to close; join briefly (the loop sleeps in 50ms
        # slices, so this is prompt).
        self._flush_timer.join(timeout=1.0)
        self._flush_now()
        for chat_id in list(self._chat_connections):
            self._close_chat_connections(chat_id)
        conn, self._catalogue_connection = self._catalogue_connection, None
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def _flush_now(self) -> None:
        """Flush buffered writes immediately, taking the flush lock.

        Used by the paths that must not wait for the timer or the count
        bound (create/rename/delete/close). Takes ``_write_lock`` so it
        cannot race the timer thread's flush.
        """
        with self._write_lock:
            self._flush_commits()

    def close_chat(self, chat_id: str) -> None:
        """Close any cached connection to a chat's database.

        After this call the chat's database file is no longer locked by the
        store and can be removed or moved.
        """
        self._close_chat_connections(chat_id)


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
    # Goal 47: the token usage dict when the column carries one; the key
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
    return message