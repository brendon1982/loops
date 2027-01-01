#!/usr/bin/env python3
"""Per-chat message operations for :class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`MessageOperations.add_message`, :meth:`MessageOperations.list_messages`,
:meth:`MessageOperations.clear_messages`, and the connection/lock/flush
plumbing they rely on. Behaviour is unchanged from the former single-module
``ralphman/chats.py``.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time

from ralphman.shared.clock import Clock, RealClock

from .base import (
    ChatNotFoundError,
    ChatStoreClosedError,
    chat_db_path,
    chat_migrations,
    sqlite_conn,
    _message_from_row,
)

logger = logging.getLogger("ralphman.chats.messages")


class MessageOperations:

    #: Fallback clock for the flush timer's sleep slices. ``ChatStore``
    #: sets ``self._clock`` in ``__init__`` (test seam); this default
    #: keeps the mixin usable standalone.
    _clock: Clock = RealClock()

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

        Raises :class:`ChatStoreClosedError` once the store has been
        closed. The closed flag is re-checked under ``_chat_conn_lock``
        immediately before a NEW connection is cached: a worker whose
        earlier ``_ensure_open`` passed can still lose the race against a
        concurrent ``close()`` (which pops and closes cached connections
        under the same lock). Caching a connection ``close()`` already
        passed over would strand an open handle on a closed store, and
        the interleaved create-vs-pop/close sequence is a race on the
        sqlite connection itself. The check runs AFTER the migration
        under the lock, so a close landing mid-migration also wins.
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
                with self._chat_conn_lock:
                    if self._closed:
                        raise ChatStoreClosedError(
                            "Chat store is closed; refusing to write after "
                            "shutdown.")
                    conn = sqlite_conn.connect(
                        chat_db_path(chat_id, self.directory),
                        journal_mode=self.journal_mode,
                        check_same_thread=False)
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
                    usage: dict = None, attachments: list = None) -> dict:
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
                            "INSERT INTO messages "
                            "(role, content, tool_calls, tool_call_id, "
                            "usage, attachments, created) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (role, content or "",
                             json.dumps(tool_calls) if tool_calls else None,
                             tool_call_id,
                             json.dumps(usage) if usage else None,
                             json.dumps(attachments) if attachments else None,
                             now),
                        )
                        row = conn.execute(
                            "SELECT seq, role, content, tool_calls, "
                            "tool_call_id, usage, attachments, created "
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
        on_start = getattr(self, "_flush_timer_started_hook", None)
        if on_start is not None:
            try:
                on_start()
            except BaseException:
                # The hook is a test-only guardrail observation point;
                # a failure there must never kill the flush timer.
                logger.warning("flush timer start hook failed", exc_info=True)
        while not self._closed:
            self._clock.sleep(min(0.05, self._flush_interval))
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
                # The retry stays, but the error is logged so a
                # persistently failing flush is diagnosable.
                logger.warning("message flush timer: flush failed, "
                               "will retry next tick", exc_info=True)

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
                # The timer retries on the next tick, but a failing
                # catalogue commit means the buffered writes did not
                # land, so record it rather than dropping it silently.
                logger.warning("message flush timer: catalogue commit "
                               "failed", exc_info=True)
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
                # Same reasoning as the catalogue commit above: the
                # chat's pending messages did not land.
                logger.warning("message flush timer: commit failed for "
                               "chat %s", chat_id, exc_info=True)

    def list_messages(self, chat_id: str) -> list[dict]:
        """Return the chat's messages, oldest first.

        Subagent-run transcript rows (``subagent_run_id`` non-NULL) are
        excluded: they are run-scoped records (see
        :mod:`ralphman.chats.subagent_runs`), not chat messages.
        """
        with self._connect_chat(chat_id) as conn:
            # The read lock keeps the timer's flush commit off this
            # connection while the SELECT runs (see _chat_read_lock).
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT seq, role, content, tool_calls, "
                            "tool_call_id, usage, attachments, created "
                            "FROM messages "
                            "WHERE subagent_run_id IS NULL "
                            "ORDER BY seq ASC"
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_message_from_row(row) for row in rows]

    def clear_messages(self, chat_id: str) -> None:
        """Delete every message in a chat (the chat itself remains)."""
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        # Chat messages only: subagent-run transcript
                        # rows are deleted with the run's chat row in the
                        # catalogue, and a chat-message clear must not
                        # wipe a live run's transcript.
                        conn.execute(
                            "DELETE FROM messages "
                            "WHERE subagent_run_id IS NULL")
                finally:
                    self._chat_busy[chat_id] -= 1
        self._touch(chat_id, time.time())
