#!/usr/bin/env python3
"""Branch operations for :class:`~ralphman.chats.store.ChatStore`.

Mixed into :class:`~ralphman.chats.store.ChatStore` via inheritance:
:meth:`BranchOperations.branch_chat` creates a new chat whose transcript
is a prefix of the source chat's messages (``seq <= at_seq``, chat
messages only), rejecting cut points that would produce an invalid
transcript with a clear error.

Prefix copy semantics (the settled sanitization policies):

* messages copy VERBATIM keeping their original seq values — SQLite
  accepts explicit-PK inserts and bumps ``sqlite_sequence`` to
  MAX(seq) automatically, so later inserts in the branch continue
  cleanly and seq keeps a stable meaning across the fork;
* run-scoped rows (``subagent_run_id`` non-NULL), queued messages, and
  catalogue side tables (card links, stop flags, subagent runs) are
  never copied: a subagent transcript stays in the source chat's DB and
  a copied ``running`` run row would make the branch's restart recovery
  resume a run whose transcript was not copied;
* a chat compaction row copies iff EVERY tool-call id it references has
  its result present in the copied prefix (id coverage, not position:
  a compaction recorded after the cut that references only pre-cut ids
  still copies);
* the new catalogue row: title ``"Branch: <source title>"`` (prefix —
  chat-list truncation hides suffixes), ``classified`` 1 (the
  auto-classifier can never rename it), ``status`` 'live',
  ``scoped_root`` copied from the source, ``position`` end of list.

Cut validity (per cut point ONLY — never a chat-level refusal): a cut
whose prefix would be a malformed transcript is rejected with
:class:`BranchCutInvalidError`. Validation keys on the park registry
(``chat_engine.park.PARKABLE_TOOL_NAMES``), not on hardcoded tool
names.

Failure posture: same as ``delete_chat``'s — no cross-DB transaction
exists in this schema style. The ordering (see ``branch_chat``) leaves
the source chat untouched on every failure path, and a half-created
branch chat is an ordinary removable chat.
"""

from __future__ import annotations

import json
import time
import uuid

from .base import ChatNotFoundError, _message_from_row


class BranchCutInvalidError(ValueError):
    """Raised when a branch cut point would produce an invalid transcript.

    A ValueError subclass (the module's error convention: callers that
    only catch ValueError keep working); the message names the source
    chat, the offending seq, and the rule that rejected it.
    """


def _import_park():
    """Import the park registry, tolerating both import layouts.

    Workspace-root layout imports ``ralphman.chat_engine.park``; the
    server/tests put ``ralphman/`` itself on sys.path, where the same
    module is ``chat_engine.park``. ``park`` has no imports of its own
    (beyond ``__future__``), so either path is cycle-free.
    """
    try:
        from ralphman.chat_engine import park
    except ImportError:
        from chat_engine import park
    return park


class BranchOperations:

    #: The branch title prefix (settled policy: a prefix survives the
    #: chat list's right-side truncation; a suffix never becomes
    #: visible).
    BRANCH_TITLE_PREFIX = "Branch: "

    def branch_chat(self, source_id: str, at_seq: int) -> dict:
        """Create a new chat from the source chat's message prefix.

        The branch's transcript is the source's chat messages with
        ``seq <= at_seq`` (inclusive), copied verbatim with their
        original seq values; run-scoped rows, queued messages, card
        links, stop flags, and subagent run records are never copied
        (see the module docstring for the settled policies). Returns
        the new chat record (the same shape as :meth:`create_chat`).

        Raises :class:`BranchCutInvalidError` when the prefix would be
        an invalid transcript (a dangling parkable call at or below the
        cut, or a tool-call group straddling it). Validation is
        per-cut-point only: the source chat may be parked, running a
        turn, or have running subagent runs — a cut below the unsafe
        region always works. Raises :class:`ChatNotFoundError` for an
        unknown source chat (the module-wide convention).
        """
        self._ensure_open()
        try:
            at_seq = int(at_seq)
        except (TypeError, ValueError) as exc:
            raise BranchCutInvalidError(
                "Branch cut must be a message seq; got %r." % at_seq) from exc
        if at_seq < 1:
            raise BranchCutInvalidError(
                "Branch cut must be a message seq (>= 1); got %r." % at_seq)
        source = self.get_chat(source_id)  # existence check
        prefix = self._load_prefix(source_id, at_seq)
        # An empty prefix is not a branchable transcript (a chat must
        # exist to be branched; creating an empty copy is what
        # create_chat is for).
        if not prefix:
            raise BranchCutInvalidError(
                "Cannot branch chat %s at seq %d: no chat messages at or "
                "before the cut (the branch would be empty)."
                % (source_id, at_seq))
        self._validate_cut(source_id, at_seq, prefix)
        new_id = self._create_branch_catalogue_row(source)
        # Ordering rationale (same posture as delete_chat: no cross-DB
        # transaction exists in this schema style): the SOURCE is fully
        # read and validated before anything is created, so every
        # validation failure leaves no trace at all. If the catalogue
        # row insert fails, nothing exists yet (benign). If the
        # per-chat copy fails after the catalogue row landed, the new
        # chat is an ordinary (empty) chat — nothing existing was
        # mutated and it is removable via delete_chat.
        try:
            covered = self._covered_compactions(source_id, prefix)
            self._copy_prefix_to_branch(new_id, prefix, covered)
        except BaseException:
            self.delete_chat(new_id)
            raise
        self._flush_now()
        return self.get_chat(new_id)

    # -- prefix load + validation -------------------------------------------

    def _load_prefix(self, chat_id: str, at_seq: int) -> list[dict]:
        """Load the source's chat messages with ``seq <= at_seq``.

        Chat messages only (run-scoped rows filtered — they are not part
        of the branch's transcript). Returns the rows shaped like
        :func:`~ralphman.chats.base._message_from_row` output plus the
        raw ``subagent_run_id``/JSON columns the copy needs verbatim.
        """
        with self._connect_chat(chat_id) as conn:
            with self._chat_read_lock(chat_id):
                self._chat_busy[chat_id] = (
                    self._chat_busy.get(chat_id, 0) + 1)
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT seq, role, content, tool_calls, "
                            "tool_call_id, usage, attachments, created "
                            "FROM messages "
                            "WHERE subagent_run_id IS NULL AND seq <= ? "
                            "ORDER BY seq ASC",
                            (at_seq,),
                        ).fetchall()
                finally:
                    self._chat_busy[chat_id] -= 1
        # _message_from_row's shape: ``tool_calls`` is a decoded list
        # (absent when empty), ``tool_call_id``/``usage``/``attachments``
        # only when set — exactly what the park helpers consume and
        # what the verbatim copy re-serializes.
        return [_message_from_row(row) for row in rows]

    def _validate_cut(self, source_id: str, at_seq: int,
                      prefix: list[dict]) -> None:
        """Reject a cut whose prefix would be an invalid transcript.

        Two rules, both over the copied prefix:

        * a PARKABLE tool call announced at or below the cut whose
          result has not landed by the cut (the "dangling window" —
          the engine deliberately leaves parkable calls dangling, so
          the prefix would carry a call that is never answered);
        * a tool-call group straddling the cut: an assistant message's
          announced call kept while its result's row is dropped, or a
          tool-result row kept whose announcing assistant is after the
          cut (cannot happen under seq ordering, but guarded anyway).

        Every check keys on the park registry
        (``PARKABLE_TOOL_NAMES``), never on hardcoded tool names.
        """
        park = _import_park()
        # 1. The dangling window: parkable calls without a result in
        #    the prefix are the parking signal — invalid for a branch
        #    that never receives the delivery.
        dangling = park.dangling_parkable_calls(prefix)
        if dangling:
            call_id = dangling[0].get("id")
            raise BranchCutInvalidError(
                "Cannot branch chat %s at seq %d: the prefix ends inside "
                "a dangling parkable call (tool call %r has no result at "
                "or before the cut). Cut at a point where every announced "
                "parkable call has its result."
                % (source_id, at_seq, call_id))
        # 2. Straddling groups over the whole prefix. ``tool_calls``
        #    is the decoded list _message_from_row produced (absent
        #    when the column is empty/corrupt).
        answered = self._answered_tool_ids(prefix)
        announced: dict[str, int] = {}
        for message in prefix:
            if message.get("role") != "assistant":
                continue
            for call in message.get("tool_calls") or []:
                call_id = call.get("id")
                if call_id:
                    announced[str(call_id)] = message["seq"]
        for call_id, seq in announced.items():
            if call_id not in answered:
                raise BranchCutInvalidError(
                    "Cannot branch chat %s at seq %d: assistant message "
                    "at seq %d announces tool call %r whose result is "
                    "after the cut (the group straddles it)."
                    % (source_id, at_seq, seq, call_id))
        for message in prefix:
            if message.get("role") != "tool":
                continue
            tool_call_id = message.get("tool_call_id")
            if tool_call_id is None:
                continue
            announcer = announced.get(str(tool_call_id))
            if announcer is None:
                # An orphan result (its announcer never persisted —
                # the repair net only fixes dangling CALLS, not
                # results whose announcer was lost). The prefix would
                # carry an orphan tool result: reject.
                raise BranchCutInvalidError(
                    "Cannot branch chat %s at seq %d: tool result row "
                    "at seq %d references tool call %r that no kept "
                    "assistant message announces."
                    % (source_id, at_seq, message["seq"], tool_call_id))
            if announcer > at_seq:
                # Cannot happen under seq ordering (the announcer is
                # in the prefix by construction), but guard it: a
                # kept result whose announcer was dropped would make
                # the API view malformed.
                raise BranchCutInvalidError(
                    "Cannot branch chat %s at seq %d: tool result at seq "
                    "%d announces before the cut point." % (source_id,
                                                            at_seq,
                                                            message["seq"]))

    @staticmethod
    def _answered_tool_ids(prefix: list[dict]) -> set:
        """The set of tool-call ids answered by a kept tool-role row."""
        return {str(m["tool_call_id"]) for m in prefix
                if m.get("role") == "tool" and m.get("tool_call_id")}

    # -- copy ---------------------------------------------------------------

    def _create_branch_catalogue_row(self, source: dict) -> str:
        """Insert the new chat's catalogue row per the settled policy.

        Title ``"Branch: <source title>"`` (prefix), ``classified`` 1
        (the auto-classifier must never rename it), ``status`` 'live'
        (the column default — stated here for the record),
        ``scoped_root`` copied from the source, ``position`` end of
        list (the ``create_chat`` convention: last position + 1).
        """
        chat_id = uuid.uuid4().hex
        now = time.time()
        title = self.BRANCH_TITLE_PREFIX + (source.get("title") or "")
        with self._catalogue() as conn:
            row = conn.execute("SELECT MAX(position) FROM chats").fetchone()
            position = (row[0] if row[0] is not None else 0.0) + 1.0
            conn.execute(
                "INSERT INTO chats (id, title, created, updated, "
                "position, classified, scoped_root) "
                "VALUES (?, ?, ?, ?, ?, 1, ?)",
                (chat_id, title, now, now, position,
                 source.get("scoped_root")),
            )
        return chat_id

    def _copy_prefix_to_branch(self, new_id: str,
                               prefix: list[dict],
                               covered: list[dict]) -> None:
        """Copy the validated prefix (messages + covered compactions).

        Both tables live in one database, so the copy is a single
        transaction per DB. Messages insert VERBATIM with their
        original seq values (see the module docstring); run-scoped
        rows are excluded from the copy by the prefix load itself.
        ``covered`` is the already-computed set of compaction rows to
        copy (loaded from the SOURCE chat — the branch's database is
        brand new and empty).
        """
        with self._connect_chat(new_id) as conn:
            with self._chat_lock(new_id):
                self._chat_pending[new_id] = (
                    self._chat_pending.get(new_id, 0) + 1)
                self._chat_busy[new_id] = (
                    self._chat_busy.get(new_id, 0) + 1)
                try:
                    with conn:  # commits on exit: the branch's messages
                        # are durable as soon as branch_chat returns.
                        for message in prefix:
                            conn.execute(
                                "INSERT INTO messages "
                                "(seq, role, content, tool_calls, "
                                "tool_call_id, usage, attachments, "
                                "created) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                (message["seq"], message["role"],
                                 message["content"],
                                 json.dumps(message["tool_calls"]) if
                                 message.get("tool_calls") else None,
                                 message.get("tool_call_id"),
                                 json.dumps(message["usage"]) if
                                 message.get("usage") else None,
                                 json.dumps(message["attachments"]) if
                                 message.get("attachments") else None,
                                 message["created"]))
                        for compaction in covered:
                            conn.execute(
                                "INSERT INTO compactions "
                                "(tool_call_ids, summary, created) "
                                "VALUES (?, ?, ?)",
                                (compaction["tool_call_ids"],
                                 compaction["summary"],
                                 compaction["created"]))
                finally:
                    self._chat_busy[new_id] -= 1

    def _covered_compactions(self, source_id: str,
                             prefix: list[dict]) -> list[dict]:
        """The source chat's compaction rows whose ids are all covered.

        The id-coverage rule: copy a chat compaction row (run-scoped
        rows excluded) iff EVERY tool-call id it references has its
        result present in the copied prefix. Position is irrelevant —
        a compaction recorded after the cut that references only
        pre-cut ids still copies. An empty id list covers trivially.
        Dropping a compaction loses no stored content (the compact
        call and its summary result are ordinary messages in the
        prefix). Rows are read from the SOURCE chat's database — the
        branch's database does not hold them yet.
        """
        covered_ids = {str(m["tool_call_id"]) for m in prefix
                       if m.get("role") == "tool" and m.get("tool_call_id")}
        with self._connect_chat(source_id) as conn:
            with self._chat_read_lock(source_id):
                self._chat_busy[source_id] = (
                    self._chat_busy.get(source_id, 0) + 1)
                try:
                    with conn:
                        rows = conn.execute(
                            "SELECT id, tool_call_ids, summary, created "
                            "FROM compactions "
                            "WHERE subagent_run_id IS NULL "
                            "ORDER BY id ASC").fetchall()
                finally:
                    self._chat_busy[source_id] -= 1
        covered = []
        for row in rows:
            try:
                ids = json.loads(row["tool_call_ids"])
            except (ValueError, TypeError):
                ids = []
            if not isinstance(ids, list):
                ids = []
            ids = [str(t) for t in ids]
            if all(tool_id in covered_ids for tool_id in ids):
                covered.append({"tool_call_ids": row["tool_call_ids"],
                                "summary": row["summary"],
                                "created": row["created"]})
        return covered
