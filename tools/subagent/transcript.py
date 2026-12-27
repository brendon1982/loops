"""``subagent_transcript`` — read a subagent run's persisted transcript.

The transcript storage does not exist yet: this module defines the read
side against an injectable store seam (the ``run_transcripts`` module
global, which the persistence layer wires) rather than against a real
store. Until the wiring lands, every call reports that no store is
wired; tests exercise the filters and rendering against an
in-memory fake.

Row contract (what the seam must yield): mappings with at least
``seq`` (int, run-ordered), ``role`` (``user`` / ``assistant`` /
``tool``), ``content`` (str), and optionally ``name`` (the tool name
for tool-call rows) and ``created`` (unix timestamp).

Output is modelled on ``goal_events`` (``tools/board_insight/events``):
seq order, filters (``after``/``limit``/``tail`` plus role and tool-name
filters), explicit truncation markers, ``error: ...`` strings; no
exception ever escapes.
"""

from __future__ import annotations

from tools.board_insight.support import (
    DEFAULT_EVENTS_LIMIT,
    MAX_EVENTS_LIMIT,
    MAX_PAYLOAD_CHARS,
    _bounded_int,
    _non_negative_int,
)
from tools.feature_board.feature_tools import _fmt_time

#: The store seam: ``run_transcripts(run_id) -> iterable of row
#: mappings``. ``None`` means no store binding is in effect; the tool
#: reports that instead of failing. The default binding (installed at
#: import) reads a run's transcript from the real
#: :class:`~ralphman.chats.store.ChatStore` through the lazily
#: configured paths module; tests may swap in a fake (and restore
#: ``_DEFAULT_RUN_TRANSCRIPTS``). Rows are projected from the stored
#: message rows at read time — messages are the single record (there
#: is deliberately no events mirror table). The tool's ``name`` filter
#: matches a tool row's tool-call name from its ``tool_calls`` JSON.
def _default_run_transcripts(run_id):
    """Project one run's stored transcript rows for the seam.

    The store is resolved through the SAME ``paths`` module the server
    configured (the plain name — ``chat_api`` reads it the same way):
    the ``ralphman.paths`` twin is a distinct, unconfigured module
    object whose ``chat_store`` slot is always ``None``, so reading the
    twin would report "no store" against a configured server (the
    twin hazard AGENTS.md documents for events_log, different organ).
    An unconfigured ``paths`` module (no chat store constructed) has no
    reachable persistence: report it the same way the ``None`` binding
    does rather than building a store over default (real-data) paths.
    """
    try:
        import paths
    except ImportError:
        try:
            from ralphman import paths
        except ImportError:
            # Running without either import flavour on sys.path (the
            # tools suites import this module standalone): no store is
            # reachable.
            return None
    store = paths.chat_store
    if store is None:
        # Unconfigured paths module: never construct a store here (that
        # would open the default data directory as a side effect).
        return None
    rows = []
    for message in store.list_subagent_messages(run_id):
        row = {"seq": message["seq"], "role": message["role"],
               "content": message["content"],
               "created": message["created"]}
        if message["role"] == "tool" and message.get("tool_calls"):
            calls = message["tool_calls"]
            if isinstance(calls, list) and calls:
                first = calls[0]
                if isinstance(first, dict) and first.get("name"):
                    row["name"] = first["name"]
        rows.append(row)
    return rows


#: The default binding, kept so tests can restore it after swapping.
_DEFAULT_RUN_TRANSCRIPTS = _default_run_transcripts

run_transcripts = _DEFAULT_RUN_TRANSCRIPTS

#: The role vocabulary the transcript filters accept.
ROLES = ("user", "assistant", "tool")


def _fmt_payload(payload) -> str:
    """Render one row's content, truncated with an explicit marker."""
    if payload is None:
        return "-"
    text = payload if isinstance(payload, str) else str(payload)
    if len(text) > MAX_PAYLOAD_CHARS:
        return text[:MAX_PAYLOAD_CHARS] + "... (truncated)"
    return text


def subagent_transcript(run_id: str, role: str = None,
                        tool_name: str = None, after: int = None,
                        limit: int = None, tail: bool = None) -> str:
    """One subagent run's transcript, through the store seam."""
    run_id = str(run_id or "").strip()
    if not run_id:
        return "error: run_id is required"
    role = str(role).strip() if role else None
    if role and role not in ROLES:
        return "error: role must be one of %s" % ", ".join(ROLES)
    tool_name = str(tool_name).strip() if tool_name else None
    after, error = _non_negative_int(after, "after")
    if error:
        return error
    limit, error = _bounded_int(limit, "limit", DEFAULT_EVENTS_LIMIT,
                                MAX_EVENTS_LIMIT)
    if error:
        return error
    if tail and after is not None:
        return "error: tail cannot be combined with after"
    if run_transcripts is None:
        # No store binding in effect (a test swapped the seam to None):
        # report it instead of calling through a non-callable.
        return ("error: no transcript store is wired for run %s"
                % run_id)
    try:
        result = run_transcripts(run_id)
    except Exception as exc:  # noqa: BLE001 - degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)
    if result is None:
        # The default binding reports an unreachable store this way
        # (unconfigured paths module) — same message as no binding.
        return ("error: no transcript store is wired for run %s"
                % run_id)
    try:
        rows = list(result)
    except Exception as exc:  # noqa: BLE001 - degrade to a tool result
        return "error: %s: %s" % (type(exc).__name__, exc)

    matching = []
    for row in rows:
        if role is not None and row.get("role") != role:
            continue
        if tool_name is not None and row.get("name") != tool_name:
            continue
        if after is not None and not (row.get("seq") or 0) > after:
            continue
        matching.append(row)
    matching.sort(key=lambda row: row.get("seq") or 0)
    total = len(matching)
    if tail:
        # Select the newest rows, but render oldest-first so the
        # transcript still reads chronologically.
        rows_shown = matching[-limit:] if limit else []
    else:
        rows_shown = matching[:limit] if limit else matching

    filters = []
    if role:
        filters.append("role=%s" % role)
    if tool_name:
        filters.append("tool=%s" % tool_name)
    if after is not None:
        filters.append("after=%s" % after)
    filter_text = (" [%s]" % ", ".join(filters)) if filters else ""
    lines = ["transcript for run %s%s: %d matching, showing %d "
             "(seq order)" % (run_id, filter_text, total, len(rows_shown))]
    if not rows_shown:
        lines.append("  (no transcript rows)")
        return "\n".join(lines)
    for row in rows_shown:
        lines.append(
            "  - seq=%s role=%s%s created=%s content=%s"
            % (row.get("seq"),
               row.get("role") or "-",
               (" name=%s" % row["name"]) if row.get("name") else "",
               _fmt_time(row.get("created")) or "-",
               _fmt_payload(row.get("content"))))
    if total > len(rows_shown):
        if tail:
            lines.append("... %d older row(s) not shown (tail, limit=%d)"
                         % (total - len(rows_shown), limit))
        else:
            lines.append("... %d more row(s) not shown (limit=%d)"
                         % (total - len(rows_shown), limit))
    return "\n".join(lines)
