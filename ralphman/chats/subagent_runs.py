#!/usr/bin/env python3
"""Subagent-run persistence for :class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance.

Where the pieces live (and why)
-------------------------------

* **Run records** live in the CATALOGUE database (``chats.db``), in the
  ``subagent_runs`` table. Listing a chat's runs must not require
  opening every per-chat database — the same shape as the
  stop-flag/card-link precedent: chat-scoped state that resolves
  before the chat's own database may exist lives in the catalogue.
* **Transcripts** live in the PER-CHAT database of the PARENT chat,
  reusing the ``messages`` and ``compactions`` tables — scoped per run
  by the nullable ``subagent_run_id`` column rather than a parallel
  table. Rationale: the run transcript has exactly the row shape a
  chat's transcript has (role/content/tool_calls/usage/attachments), so
  a column keeps one seq sequence, one set of row converters, and the
  existing migrations meaningful; a separate ``subagent_messages``
  table would duplicate the schema for identical rows. Chat messages
  carry ``NULL`` and are untouched by every run-scoped query.
* **No events mirror table**: messages are the single record. Views
  that want an event-shaped stream project from these rows at read
  time (the ``subagent_transcript`` tool does exactly that).

Status transitions are plain column updates: the runner (a separate
layer) owns WHEN they change; this module owns storage only.
"""

from __future__ import annotations

import json
import time
import uuid

from .base import _compaction_from_row, _message_from_row
from .subagent_projection import (publish_subagent_message,
                                  publish_subagent_run_status)

#: The run status vocabulary. ``running`` is the state a freshly
#: created run starts in; the terminal states are what a finished run
#: rests in.
RUN_STATUSES = ("running", "complete", "failed", "cancelled")


#: The columns every run-record SELECT lists (one constant so the
#: projection and the row converter cannot drift).
_RUN_COLUMNS = ("id, chat_id, brief, label, status, iterations, "
                "tokens_in, tokens_out, report, error, interruptions, "
                "started, finished, tool_call_id, workspace")


def _run_from_row(row) -> dict:
    """Build one run record from its catalogue row."""
    return {
        "id": row["id"],
        "chat_id": row["chat_id"],
        "brief": row["brief"],
        "label": (row["label"]
                  if "label" in row.keys() else None),
        "status": row["status"],
        "iterations": row["iterations"],
        "tokens_in": row["tokens_in"],
        "tokens_out": row["tokens_out"],
        "report": _decode_report(row["report"]),
        "error": row["error"] if "error" in row.keys() else None,
        "interruptions": (row["interruptions"]
                          if "interruptions" in row.keys() else 0),
        # Rows read through a projection without the column (or a
        # database predating the migration) simply have no call id.
        "tool_call_id": (row["tool_call_id"]
                         if "tool_call_id" in row.keys() else None),
        # NULL means the row predates the workspace column (or was
        # created without one): readers fall back to the legacy
        # resolution chain for it (worker + recovery).
        "workspace": (row["workspace"]
                      if "workspace" in row.keys() else None),
        "started": row["started"],
        "finished": row["finished"],
    }


def _decode_report(raw) -> dict | None:
    """Decode a stored report payload (JSON text or None).

    A row written before the report column existed — or a NULL —
    decodes to ``None``; malformed JSON is treated the same way (the
    report is a payload, never a crash surface for readers).
    """
    if not raw:
        return None
    try:
        decoded = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return decoded if isinstance(decoded, dict) else None


def _token_total(value) -> int:
    """Coerce a caller-supplied token tally to a non-negative int.

    Raises ``ValueError`` on anything that is not an int (or a
    string/int coercion of one); callers pass model-reported counts.
    """
    if value is None:
        return 0
    total = int(value)
    if total < 0:
        raise ValueError("Token tallies must be non-negative: %r" % value)
    return total


class SubagentRunOperations:

    # -- run records (catalogue) --------------------------------------------

    def create_subagent_run(self, chat_id: str, brief: str,
                            run_id: str = None,
                            tool_call_id: str = None,
                            label: str = None,
                            workspace: str = None) -> dict:
        """Create a run record for a chat. Returns the stored run.

        The run starts in ``running`` status with zero tallies; the
        brief (the system-prompt text handed to the subagent) is
        stored verbatim. ``run_id`` defaults to a fresh uuid4 hex.
        ``tool_call_id`` is the parent chat's dangling tool-call id
        that parked the turn and started this run (delivery matches
        results to calls with it); ``None`` leaves it unset.
        ``label`` is the parent-supplied display name (optional).
        ``workspace`` is the ABSOLUTE directory path the run works in
        (the spawn tool's mandatory scope, already validated); it is
        persisted so the worker and recovery execute the run against
        the stored value. ``None`` is the pre-migration legacy shape
        (no stored scope; readers fall back to the legacy resolution
        chain). Raises :class:`ChatNotFoundError` for an unknown chat
        (same convention as every other store method).
        """
        self._ensure_open()
        self.get_chat(chat_id)  # existence check
        run_id = str(run_id) if run_id else uuid.uuid4().hex
        now = time.time()
        with self._catalogue() as conn:
            conn.execute(
                "INSERT INTO subagent_runs "
                "(id, chat_id, brief, label, status, iterations, "
                "tokens_in, tokens_out, started, finished, tool_call_id, "
                "workspace) "
                "VALUES (?, ?, ?, ?, 'running', 0, 0, 0, ?, NULL, ?, ?)",
                (run_id, chat_id, brief or "", label, now, tool_call_id,
                 workspace),
            )
            row = conn.execute(
                "SELECT %s FROM subagent_runs WHERE id = ?" % _RUN_COLUMNS,
                (run_id,),
            ).fetchone()
        self._flush_now()
        return _run_from_row(row)

    def get_subagent_run(self, run_id: str) -> dict:
        """Return one run record. Raises ``KeyError`` when unknown."""
        with self._catalogue() as conn:
            row = conn.execute(
                "SELECT %s FROM subagent_runs WHERE id = ?" % _RUN_COLUMNS,
                (run_id,),
            ).fetchone()
        if row is None:
            raise KeyError("Unknown subagent run: %r" % run_id)
        return _run_from_row(row)

    def list_subagent_runs(self, chat_id: str) -> list[dict]:
        """Return the chat's run records, oldest start first."""
        with self._catalogue() as conn:
            rows = conn.execute(
                "SELECT %s FROM subagent_runs WHERE chat_id = ? "
                "ORDER BY started ASC, id ASC" % _RUN_COLUMNS,
                (chat_id,),
            ).fetchall()
        return [_run_from_row(row) for row in rows]

    def list_running_subagent_runs(self) -> list[dict]:
        """Every run record still in ``running``, oldest start first.

        The restart-recovery scan: a run left ``running`` by a crash is
        the resume candidate (the transcript is the state). Catalogue-
        only read — no per-chat database is opened for a run that never
        grew a transcript.
        """
        with self._catalogue() as conn:
            rows = conn.execute(
                "SELECT %s FROM subagent_runs WHERE status = 'running' "
                "ORDER BY started ASC, id ASC" % _RUN_COLUMNS,
            ).fetchall()
        return [_run_from_row(row) for row in rows]

    def update_subagent_run_status(self, run_id: str, status: str,
                                   iterations: int = None,
                                   tokens_in: int = None,
                                   tokens_out: int = None,
                                   finished: bool = False,
                                   error: str = None) -> dict:
        """Plain column updates on a run record. Returns the stored run.

        Only the provided fields change: ``iterations``/``tokens_*``
        overwrite when given (the runner reports cumulative tallies),
        ``error`` records the failure reason (``None`` leaves the
        column alone — clearing is not a use case), and
        ``finished=True`` stamps the finish time (a terminal status
        transition). Raises ``ValueError`` for a status outside
        :data:`RUN_STATUSES` and ``KeyError`` for an unknown run.
        """
        self._ensure_open()
        if status not in RUN_STATUSES:
            raise ValueError("Invalid subagent run status: %r" % status)
        sets = ["status = ?"]
        params = [status]
        if iterations is not None:
            sets.append("iterations = ?")
            params.append(int(iterations))
        if tokens_in is not None:
            sets.append("tokens_in = ?")
            params.append(_token_total(tokens_in))
        if tokens_out is not None:
            sets.append("tokens_out = ?")
            params.append(_token_total(tokens_out))
        if finished:
            sets.append("finished = ?")
            params.append(time.time())
        if error is not None:
            sets.append("error = ?")
            params.append(error)
        params.append(run_id)
        with self._catalogue() as conn:
            cursor = conn.execute(
                "UPDATE subagent_runs SET %s WHERE id = ?"
                % ", ".join(sets), params)
            if cursor.rowcount == 0:
                raise KeyError("Unknown subagent run: %r" % run_id)
        self._flush_now()
        return self.get_subagent_run(run_id)

    def note_subagent_interruption(self, run_id: str) -> int:
        """Count one restart-recovery interruption. Returns the new count.

        The guard's durable state: the recovery resume repairs the
        dangling shape with interruption placeholders and increments
        this counter; a SECOND consecutive interruption (count >= 2)
        is a crash loop and fails the run instead of resuming it again.
        A run that resumes clean (nothing dangling) never calls this —
        the counter is the consecutive-interruption signal, not a
        lifetime tally. ``KeyError`` for an unknown run.
        """
        self._ensure_open()
        with self._catalogue() as conn:
            cursor = conn.execute(
                "UPDATE subagent_runs SET interruptions = "
                "COALESCE(interruptions, 0) + 1 WHERE id = ?", (run_id,))
            if cursor.rowcount == 0:
                raise KeyError("Unknown subagent run: %r" % run_id)
            row = conn.execute(
                "SELECT interruptions FROM subagent_runs WHERE id = ?",
                (run_id,)).fetchone()
        self._flush_now()
        return int(row["interruptions"] or 0)

    def finish_subagent_run(self, run_id: str, status: str,
                            report: dict = None,
                            iterations: int = None,
                            tokens_in: int = None,
                            tokens_out: int = None,
                            error: str = None) -> dict:
        """One terminal transition: status + report + tallies + finish.

        The runner's end-of-run write is a single atomic statement so
        the report payload, the failure reason, the tallies, and the
        terminal status can never be observed half-written.
        ``status`` must be terminal
        (``complete``/``failed``/``cancelled``); the finish time is
        always stamped. The report is persisted as JSON text (``None``
        clears it); ``error`` (when given) records the failure reason.
        Same validation as
        :meth:`update_subagent_run_status` (``ValueError`` for a bad
        status, ``KeyError`` for an unknown run).

        After the commit, a best-effort ``subagent_run_status`` event
        is published on the run's chat channel (the terminal-finish
        seam of the live subagents dialog: push hint only — clients
        reconcile by refetching; a failed publish never breaks the
        finish).
        """
        self._ensure_open()
        if status not in ("complete", "failed", "cancelled"):
            raise ValueError(
                "finish_subagent_run needs a terminal status "
                "(complete/failed/cancelled), got: %r" % status)
        sets = ["status = ?", "finished = ?"]
        params = [status, time.time()]
        if iterations is not None:
            sets.append("iterations = ?")
            params.append(int(iterations))
        if tokens_in is not None:
            sets.append("tokens_in = ?")
            params.append(_token_total(tokens_in))
        if tokens_out is not None:
            sets.append("tokens_out = ?")
            params.append(_token_total(tokens_out))
        if error is not None:
            sets.append("error = ?")
            params.append(error)
        sets.append("report = ?")
        params.append(json.dumps(report) if report is not None else None)
        params.append(run_id)
        with self._catalogue() as conn:
            cursor = conn.execute(
                "UPDATE subagent_runs SET %s WHERE id = ?"
                % ", ".join(sets), params)
            if cursor.rowcount == 0:
                raise KeyError("Unknown subagent run: %r" % run_id)
        self._flush_now()
        run = self.get_subagent_run(run_id)
        publish_subagent_run_status(self, run["chat_id"], run_id, status)
        return run

    # -- transcripts (parent chat's per-chat database) -----------------------

    def _resolve_run(self, run_id: str) -> dict:
        """Return the run record, or raise ``KeyError`` when unknown.

        The transcript methods resolve the run first so the parent
        chat's database is connected (and migrated) by
        ``_connect_chat`` — a run id from a deleted chat then fails
        here with a clear error instead of an obscure SQL error.
        """
        return self.get_subagent_run(run_id)

    def append_subagent_message(self, run_id: str, role: str,
                                content: str = "", tool_calls=None,
                                tool_call_id: str = None,
                                usage: dict = None,
                                attachments: list = None) -> dict:
        """Append one message to a run's transcript. Returns the message.

        The row carries the parent chat's ``chat_id`` connection (via
        ``_connect_chat``) and the run-scoped ``subagent_run_id``; the
        chat's own message list is never affected. Same role
        validation and durability contract as :meth:`add_message`
        (per-message commit; the catalogue ``updated`` stamp is left
        alone — a background run does not reorder the chat list).

        After the commit, a best-effort ``subagent_message`` event is
        published on the chat's own channel (the append seam of the
        live subagents dialog: the row is the single record, the
        event is a push hint — a failed publish never breaks the
        append; clients reconcile on the next open or refetch).
        """
        self._ensure_open()
        if role not in ("system", "user", "assistant", "tool"):
            raise ValueError("Invalid message role: %r" % role)
        run = self._resolve_run(run_id)
        chat_id = run["chat_id"]
        now = time.time()
        with self._connect_chat(chat_id) as conn:
            with self._chat_lock(chat_id):
                self._chat_pending[chat_id] = (
                    self._chat_pending.get(chat_id, 0) + 1)
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:  # commits on exit: same durability as add_message
                        cursor = conn.execute(
                            "INSERT INTO messages "
                            "(role, content, tool_calls, tool_call_id, "
                            "usage, attachments, subagent_run_id, created) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (role, content or "",
                             json.dumps(tool_calls) if tool_calls else None,
                             tool_call_id,
                             json.dumps(usage) if usage else None,
                             json.dumps(attachments) if attachments else None,
                             run_id, now),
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
        publish_subagent_message(self, chat_id, run_id, message)
        return message

    def list_subagent_model_seqs(self, run_id: str) -> list[int]:
        """Seqs of the run's assistant rows, oldest first.

        The projection anchor for the event-view shaping: the
        iteration numbering depends on every assistant row before a
        row, not just the ones in a paged read's page, so the reader
        fetches the seq spine once per request (seq-only scan).
        """
        run = self._resolve_run(run_id)
        chat_id = run["chat_id"]
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT seq FROM messages "
                            "WHERE subagent_run_id = ? AND role = 'assistant' "
                            "ORDER BY seq ASC", (run_id,)).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [row["seq"] for row in rows]

    def list_subagent_messages(self, run_id: str, after_seq: int = 0,
                               limit: int = None) -> list[dict]:
        """Return the run's transcript rows, oldest first, seq-scoped.

        ``after_seq`` skips rows at or below that seq (streaming
        resume); ``limit`` caps the returned rows (``None`` = all).
        Returns ``[]`` for a run with no transcript rows.
        """
        run = self._resolve_run(run_id)
        chat_id = run["chat_id"]
        sql = ("SELECT seq, role, content, tool_calls, tool_call_id, "
               "usage, attachments, created FROM messages "
               "WHERE subagent_run_id = ? AND seq > ? ORDER BY seq ASC")
        params = [run_id, int(after_seq)]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(sql, params).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_message_from_row(row) for row in rows]

    def record_subagent_compaction(self, run_id: str, tool_call_ids,
                                   summary: str) -> dict:
        """Record one compaction against a run's transcript.

        Same row shape as :meth:`record_compaction` (stripped
        tool-call ids JSON plus summary), scoped to the run via
        ``subagent_run_id`` so the chat's own compaction list is
        untouched. Returns the stored record.
        """
        self._ensure_open()
        run = self._resolve_run(run_id)
        chat_id = run["chat_id"]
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
                            "INSERT INTO compactions "
                            "(tool_call_ids, summary, subagent_run_id, created) "
                            "VALUES (?, ?, ?, ?)",
                            (json.dumps(ids), summary or "", run_id, now),
                        )
                        row = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions WHERE id = ?",
                            (cursor.lastrowid,),
                        ).fetchone()
                finally:
                    self._chat_busy[chat_id] -= 1
        return _compaction_from_row(row)

    def list_subagent_compactions(self, run_id: str) -> list[dict]:
        """Return the run's recorded compactions, oldest first."""
        run = self._resolve_run(run_id)
        chat_id = run["chat_id"]
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = self._chat_busy.get(chat_id, 0) + 1
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions WHERE subagent_run_id = ? "
                            "ORDER BY id ASC",
                            (run_id,),
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        return [_compaction_from_row(row) for row in rows]
