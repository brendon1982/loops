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
    from . import core as migrations
except ImportError:  # loaded as a bare top-level module (ralphman/ on sys.path)
    import core as migrations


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
    # The once-per-chat auto-classifier guard: a DB column (not
    # an in-memory set) so the guarantee survives restarts and concurrent
    # workers cannot double-classify. Existing rows are backfilled with 0
    # (not yet classified) by the DEFAULT.
    migrations.add_column(conn, "chats", "classified",
                          "INTEGER NOT NULL DEFAULT 0")


@migrations.migration(3, "add position column to chats catalogue")
def _add_position_column(conn):
    # Explicit ordering for the chat list, mirroring the board's
    # ``cards.position`` (REAL, midpoint-insert semantics). Nullable REAL:
    # existing rows are backfilled below in creation order (1.0, 2.0, ...)
    # so the current ``created ASC, id ASC`` order is preserved; new chats
    # append at the end (last position + 1).
    migrations.add_column(conn, "chats", "position", "REAL")
    rows = conn.execute(
        "SELECT id FROM chats WHERE position IS NULL "
        "ORDER BY created ASC, id ASC"
    ).fetchall()
    for index, row in enumerate(rows, start=1):
        conn.execute("UPDATE chats SET position = ? WHERE id = ?",
                     (float(index), row[0]))


@migrations.migration(6, "add scoped_root column to chats catalogue")
def _add_scoped_root_column(conn):
    # The chat's workspace scope: the source root this chat belongs to.
    # Nullable TEXT — NULL means "use the server default scope" (the
    # resolved source root), so existing rows keep their server-scoped
    # behavior with no backfill. The table lives in the catalogue
    # database: the scope must be resolvable before the chat's own
    # database exists.
    migrations.add_column(conn, "chats", "scoped_root", "TEXT")


@migrations.migration(5, "create chat_card_links table")
def _create_chat_card_links_table(conn):
    # Many-to-many links between chats and board cards (goals and
    # features), so repeated "ask agent" actions return the user to the
    # same chat. The table lives in the catalogue database: links must
    # be resolvable before any per-chat database exists. The link stores
    # the card id only — no foreign key into the board database (a
    # separate database file; SQLite cannot cross-DB constrain).
    # Orphaned-link rule: a link whose chat is deleted is removed with
    # it; the lookup side treats a miss as "no chat yet".
    conn.execute(
        """CREATE TABLE IF NOT EXISTS chat_card_links (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               chat_id TEXT NOT NULL,
               card_id TEXT NOT NULL,
               card_kind TEXT NOT NULL,
               created REAL NOT NULL,
               UNIQUE (chat_id, card_id, card_kind)
           )"""
    )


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
    # Persist the token usage (prompt/completion/total counts)
    # reported by the model on each assistant message, so the history
    # carries a point-in-time series of context sizes. Nullable JSON
    # text: messages without usage (user/tool turns, older assistant
    # messages) keep NULL.
    migrations.add_column(conn, "messages", "usage", "TEXT")


@migrations.migration(3, "create compactions table")
def _create_compactions_table(conn):
    # The storage layer for chat compaction. One row per
    # recorded compaction: the tool-call ids whose results were stripped
    # from the API view (JSON array text) and the summary the model
    # wrote. The table lives in the per-chat database, so it is
    # chat-scoped implicitly (no chat_id column). Nullable columns and
    # no backfill: existing messages are untouched, and the table starts
    # empty. The compact tool writes rows via
    # ``ChatStore.record_compaction``.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS compactions (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               tool_call_ids TEXT NOT NULL,
               summary TEXT NOT NULL DEFAULT '',
               created REAL NOT NULL
           )"""
    )


@migrations.migration(4, "create chat_stop_flags table")
def _create_chat_stop_flags_table(conn):
    # The durable per-chat stop flag. One row per chat whose
    # stop was requested (chat-level stop: the flag suppresses future
    # watch resume turns, not just the current turn object). The table
    # lives in the catalogue database: the flag is looked up before a
    # resume turn can start, so it must be resolvable even when the
    # chat's own database does not exist yet. The flag
    # is cleared only by an explicit user action (sending a message or
    # cancelling the watch), never automatically. Durable by design: an
    # in-memory flag would be lost on restart and re-open the loop the
    # user just stopped.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS chat_stop_flags (
               chat_id TEXT PRIMARY KEY,
               created REAL NOT NULL
           )"""
    )


@migrations.migration(5, "add attachments column to messages table")
def _add_attachments_column(conn):
    # Persist image attachments (name, mime, base64 data) on the message
    # that carried them, so the stored transcript is the durable home for
    # the bytes. Nullable JSON text: messages without attachments keep
    # NULL, and existing rows are not backfilled.
    migrations.add_column(conn, "messages", "attachments", "TEXT")


@migrations.migration(6, "create queued_messages table")
def _create_queued_messages_table(conn):
    # Per-chat queued user messages: text submitted while the chat is
    # busy, held until dispatch. One row per queued item (text plus
    # creation timestamp). The table lives in the per-chat database, so
    # it is chat-scoped implicitly (no chat_id column). Queued items are
    # deliberately NOT stored in ``messages``: they must never leak into
    # the transcript, windowing, or replay.
    conn.execute(
        """CREATE TABLE IF NOT EXISTS queued_messages (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               text TEXT NOT NULL,
               created REAL NOT NULL
           )"""
    )


@migrations.migration(7, "add attachments column to queued_messages table")
def _add_queued_attachments_column(conn):
    # Image attachments (name, mime, base64 data) on a queued message,
    # in the same nullable JSON text format as ``messages.attachments``:
    # a busy send with attachments enqueues them and the dispatcher
    # hands them to the turn exactly as a direct send would. Existing
    # rows keep NULL (no backfill) — a queued message enqueued before
    # this column existed simply has no attachments.
    migrations.add_column(conn, "queued_messages", "attachments", "TEXT")


@migrations.migration(7, "create subagent_runs table")
def _create_subagent_runs_table(conn):
    # One row per subagent run, scoped to its parent chat. The table
    # lives in the catalogue database: listing a chat's runs must not
    # require opening the chat's own database (the stop-flags /
    # card-links precedent — chat-scoped state that resolves before
    # the per-chat database exists). No foreign key into ``chats``
    # (SQLite cannot cross-statement constrain in this schema style);
    # ``delete_chat`` removes a chat's run rows explicitly. The run's
    # TRANSCRIPT is not here: transcript rows reuse the per-chat
    # ``messages``/``compactions`` tables of the parent chat, scoped by
    # the ``subagent_run_id`` column (see the per-chat migration).
    conn.execute(
        """CREATE TABLE IF NOT EXISTS subagent_runs (
               id TEXT PRIMARY KEY,
               chat_id TEXT NOT NULL,
               brief TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'running',
               iterations INTEGER NOT NULL DEFAULT 0,
               tokens_in INTEGER NOT NULL DEFAULT 0,
               tokens_out INTEGER NOT NULL DEFAULT 0,
               started REAL NOT NULL,
               finished REAL
           )"""
    )


@migrations.migration(8, "add subagent_run_id column to messages table")
def _add_subagent_run_id_to_messages(conn):
    # The run-scoping column for the parent chat's transcript tables.
    # Nullable: NULL means "a plain chat message" (every pre-existing
    # row and every normal ``add_message`` write), so no backfill and
    # no behaviour change for the chat's own message list. A non-NULL
    # value scopes the row to one subagent run's transcript (which
    # lives in the parent chat's per-chat database — same row shape,
    # shared seq sequence; see ``ralphman/chats/subagent_runs.py``).
    migrations.add_column(conn, "messages", "subagent_run_id", "TEXT")


@migrations.migration(9, "add subagent_run_id column to compactions table")
def _add_subagent_run_id_to_compactions(conn):
    # The same run scoping on the compactions table: a compaction of a
    # subagent run's transcript is recorded against the run, not the
    # chat. Nullable — NULL means "the chat's own compaction".
    migrations.add_column(conn, "compactions", "subagent_run_id", "TEXT")


@migrations.migration(10, "add report column to subagent_runs table")
def _add_subagent_report_column(conn):
    # The filed report payload: the arguments the model handed to the
    # ``subagent_report`` tool, persisted as JSON text when the run
    # ends. Nullable — a run that ends without filing one (the
    # failure the runner's contract defines) keeps NULL. The runner
    # owns when the column is written; the store API owns the write.
    migrations.add_column(conn, "subagent_runs", "report", "TEXT")


@migrations.migration(11, "add error column to subagent_runs table")
def _add_subagent_error_column(conn):
    # The failure reason of a run that ended ``failed``: the runner's
    # diagnostic text (the exception, the max-iterations message, a
    # duplicate-loop stop). Nullable — a complete or cancelled run
    # keeps NULL. Plain text, not a payload: readers treat it as
    # informational (it is never the report).
    migrations.add_column(conn, "subagent_runs", "error", "TEXT")


@migrations.migration(12, "add interruptions counter to subagent_runs table")
def _add_subagent_interruptions_column(conn):
    # The restart-recovery guard's durable counter: how many times
    # this run's resume found a dangling announced tool call (a
    # crash between announce and result) and repaired it with an
    # interruption placeholder. A second consecutive interruption for
    # the same run is a crash loop and fails the run instead of
    # resuming it again. Plain integer (DEFAULT 0): existing rows
    # count zero past interruptions; the runner's own success paths
    # never touch it.
    migrations.add_column(conn, "subagent_runs", "interruptions",
                          "INTEGER NOT NULL DEFAULT 0")


@migrations.migration(13, "add tool_call_id column to subagent_runs table")
def _add_subagent_tool_call_id_column(conn):
    # The parent chat's dangling tool-call id that parked the turn and
    # started this run. Delivery matches each dangling subagent call_id
    # to its run with this column, so a batch of subagent calls delivers
    # one result per call_id instead of guessing order. Nullable — a
    # run started outside a parked turn (none today) keeps NULL.
    migrations.add_column(conn, "subagent_runs", "tool_call_id", "TEXT")


@migrations.migration(14, "add label column to subagent_runs table")
def _add_subagent_label_column(conn):
    # The parent-supplied display name for the run (the ``subagent``
    # tool's optional ``label`` parameter). Purely presentational:
    # the digest header and any future listing show it. Nullable — a
    # run created without a label keeps NULL.
    migrations.add_column(conn, "subagent_runs", "label", "TEXT")


@migrations.migration(15, "add archived flag to chats catalogue")
def _add_archived_column(conn):
    # The archive flag: 1 hides a chat from the live list (the live
    # list contract) and surfaces it only in the archived listing; 0 is
    # an ordinary chat. Archived chats keep their transcript, position,
    # and links — archiving hides, it never deletes. Existing rows are
    # backfilled with 0 (not archived) by the DEFAULT.
    migrations.add_column(conn, "chats", "archived",
                          "INTEGER NOT NULL DEFAULT 0")


@migrations.migration(16, "add status enum column to chats catalogue")
def _add_status_column(conn):
    # The chat status enum replaces the boolean ``archived`` flag: one
    # ``status`` value per chat — 'live', 'do_later', or 'archived'.
    # The live list shows only 'live' chats; every other status is
    # listed per-status. Existing rows are backfilled with the DEFAULT
    # ('live'); the archived-flag rows are migrated to 'archived'
    # immediately after the column is added (same transaction).
    migrations.add_column(conn, "chats", "status",
                          "TEXT NOT NULL DEFAULT 'live'")
    conn.execute("UPDATE chats SET status = 'archived' WHERE archived = 1")


@migrations.migration(17, "drop archived flag from chats catalogue")
def _drop_archived_column(conn):
    # The ``archived`` boolean is fully superseded by the ``status``
    # enum (added in the previous migration, which backfilled the
    # archived rows). SQLite supports ``DROP COLUMN`` since 3.35; the
    # guard keeps older SQLite builds working (the column stays, but
    # nothing reads or writes it).
    row = conn.execute("SELECT sqlite_version()").fetchone()
    parts = (row[0] or "0").split(".")
    major, minor = int(parts[0]), int(parts[1])
    if (major, minor) >= (3, 35):
        conn.execute("ALTER TABLE chats DROP COLUMN archived")


@migrations.migration(18, "add workspace column to subagent_runs table")
def _add_subagent_workspace_column(conn):
    # The run's workspace scope: the ABSOLUTE directory path the
    # mandatory ``workspace`` spawn argument resolved to at spawn time.
    # The worker and the recovery path execute the run against this
    # stored value — never the spawning chat's scope and never the
    # server default (a per-spawn scope removes the fallback entirely;
    # the fallback created stray temp folders in the source root).
    # Nullable: a row created before this migration keeps NULL and the
    # worker falls back to the legacy resolution chain for it; no
    # backfill.
    migrations.add_column(conn, "subagent_runs", "workspace", "TEXT")


#: The catalogue database schema (``data/chats.db``).
CHATS_SCHEMA = migrations.Schema("chats", [_create_chats_table,
                                           _add_classified_column,
                                           _add_position_column,
                                           _create_chat_stop_flags_table,
                                           _create_chat_card_links_table,
                                           _add_scoped_root_column,
                                           _create_subagent_runs_table,
                                           _add_subagent_report_column,
                                           _add_subagent_error_column,
                                           _add_subagent_interruptions_column,
                                           _add_subagent_tool_call_id_column,
                                           _add_subagent_label_column,
                                           _add_archived_column,
                                           _add_status_column,
                                           _drop_archived_column,
                                           _add_subagent_workspace_column])

#: The per-chat message database schema (``data/chats/chat-<id>.db``).
CHAT_MESSAGES_SCHEMA = migrations.Schema(
    "chat-messages", [_create_messages_table, _add_usage_column,
                      _create_compactions_table, _add_attachments_column,
                      _create_queued_messages_table,
                      _add_queued_attachments_column,
                      _add_subagent_run_id_to_messages,
                      _add_subagent_run_id_to_compactions])

migrations.register(CHATS_SCHEMA)
migrations.register(CHAT_MESSAGES_SCHEMA)
