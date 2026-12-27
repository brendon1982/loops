"""The six core goal tools: list, read, create, update, delete, move.

Each tool is a pure function taking a ``BoardStore`` (obtained via
:func:`tools.feature_board.board_support.get_board_store`) plus its arguments, and
returning a model-visible result string. Errors are always ``error: ...``
strings; no exception escapes a tool.

The tools talk to the Kanban catalogue through
:class:`ralphman.board.BoardStore` and to each goal's goal text
(``goal`` table: title/body) through plain stdlib ``sqlite3`` —
the same layout ``ralphman/board_api.py`` uses.

The shared constants, tool specs, goal-db helpers, and formatting
helpers live in focused sibling modules:

- ``tools/feature_board/goal_specs.py`` — the constants and ``TOOL_SPEC``s.
- ``tools/feature_board/goal_support.py`` — goal-db access and formatting helpers.

This module re-exports their public names so
``from tools.feature_board.goal_tools import ...`` keeps working unchanged.

Registration
------------

The ``TOOL_SPEC``s are appended to the chat registry's ``TOOLS`` list
(``tools/chat_support/chat_registry.py``); dispatch and labelling live in
``tools/core.py``. Goal tools are chat-only and never registered for
the loops.
"""

from __future__ import annotations

from tools.feature_board.goal_specs import COLUMNS
from tools.feature_board.goal_specs import DEFAULT_HISTORY_LIMIT
from tools.feature_board.goal_specs import DEFAULT_LIST_LIMIT
from tools.feature_board.goal_specs import EDITABLE_COLUMN
from tools.feature_board.goal_specs import GOAL_CORE_TOOL_SPECS
from tools.feature_board.goal_specs import GOAL_ROW_ID
from tools.feature_board.goal_specs import MAX_HISTORY_LIMIT
from tools.feature_board.goal_specs import MAX_LIST_LIMIT
from tools.feature_board.goal_specs import TOOL_NAME_CREATE
from tools.feature_board.goal_specs import TOOL_NAME_DELETE
from tools.feature_board.goal_specs import TOOL_NAME_LIST
from tools.feature_board.goal_specs import TOOL_NAME_MOVE
from tools.feature_board.goal_specs import TOOL_NAME_READ
from tools.feature_board.goal_specs import TOOL_NAME_STOP
from tools.feature_board.goal_specs import TOOL_NAME_UPDATE
from tools.feature_board.goal_specs import TOOL_SPEC_CREATE
from tools.feature_board.goal_specs import TOOL_SPEC_DELETE
from tools.feature_board.goal_specs import TOOL_SPEC_LIST
from tools.feature_board.goal_specs import TOOL_SPEC_MOVE
from tools.feature_board.goal_specs import TOOL_SPEC_READ
from tools.feature_board.goal_specs import TOOL_SPEC_STOP
from tools.feature_board.goal_specs import TOOL_SPEC_UPDATE
from tools.feature_board.goal_support import _connect_goal_db
from tools.feature_board.goal_support import _error
from tools.feature_board.goal_support import _fmt_blocked_by
from tools.feature_board.goal_support import _fmt_comment_rows
from tools.feature_board.goal_support import _fmt_goal_line
from tools.feature_board.goal_support import _fmt_iterations_marker
from tools.feature_board.goal_support import _fmt_goal_record
from tools.feature_board.goal_support import _fmt_history_rows
from tools.feature_board.goal_support import _fmt_iterations_section
from tools.feature_board.goal_support import _fmt_link_rows
from tools.feature_board.goal_support import _fmt_time
from tools.feature_board.goal_support import _positive_int
from ralphman.board import resolve_goal_db
from tools.feature_board.goal_stop_support import stop_goal_loop
from tools.feature_board.goal_support import read_goal_text
from tools.feature_board.goal_support import read_iterations_summary
from tools.feature_board.goal_support import write_goal_text


# -- the tools ------------------------------------------------------------------

def goal_list(store, column: str = None, search: str = None,
              limit: int = None, tag: str = None) -> str:
    """List goals grouped by column in board order.

    Goals that have loop iterations carry a compact run annotation on
    their row (e.g. ``3 iters / 34 steps``); goals that never ran show
    none, and a goal DB that exists but cannot be read shows
    ``run=? iters``. The listing never fails because of it.
    """
    column = str(column).strip() if column else None
    if column is not None and column not in COLUMNS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    search = str(search).strip() if search else None
    tag = str(tag).strip().lower() if tag else None
    limit, error = _positive_int(limit, "limit", MAX_LIST_LIMIT)
    if error:
        return error
    if limit is None:
        limit = DEFAULT_LIST_LIMIT

    try:
        if tag:
            goals = store.cards_with_tag(tag)
        else:
            goals = store.list_cards()
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    if column:
        goals = [g for g in goals if g["column"] == column]
    if search:
        needle = search.lower()
        goals = [g for g in goals if needle in g["title"].lower()]

    total = len(goals)
    shown = goals[:limit]
    grouped: dict = {}
    for goal in shown:
        grouped.setdefault(goal["column"], []).append(goal)

    lines = []
    for name in COLUMNS:
        if column and name != column:
            continue
        group = grouped.get(name, [])
        lines.append("%s (%d):" % (name, len(group)))
        for goal in group:
            # Run annotation is strictly additive and degrades to an
            # empty marker (read_iterations_summary never raises).
            annotation = _fmt_iterations_marker(
                read_iterations_summary(_resolve_goal_db(goal)))
            lines.append(_fmt_goal_line(goal, annotation=annotation))
    if total > len(shown):
        lines.append(f"... {total - len(shown)} more goal(s) not shown "
                     f"(limit={limit})")
    return "\n".join(lines)


def _resolve_goal_db(goal: dict) -> str:
    """Resolve a card row's stored ``goal_db`` hint to its live path.

    Cards are read from the catalogue, so a stored absolute path may be
    stale after a data-directory relocation; the canonical location is
    derived from the card id instead.
    """
    return resolve_goal_db(goal.get("goal_db"), goal.get("id"))


def _resolve_goal(store, goal_id: str = None, title: str = None):
    """Resolve (goal, error). goal_id wins over title; title must be unique."""
    goal_id = str(goal_id).strip() if goal_id else ""
    title = str(title).strip() if title else ""
    if not goal_id and not title:
        return None, "error: goal_id or title is required"
    try:
        if goal_id:
            return store.get_card(goal_id), None
        matches = [c for c in store.list_cards() if c["title"] == title]
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return None, _error(exc)
    if not matches:
        return None, f"error: no goal with title {title!r}"
    if len(matches) > 1:
        ids = ", ".join(c["id"] for c in matches)
        return None, (f"error: title {title!r} matches {len(matches)} goals "
                      f"({ids}); use goal_id instead")
    return matches[0], None


def goal_read(store, goal_id: str = None, title: str = None,
              history_limit: int = None) -> str:
    """Full detail for one goal: record + goal text + recent history.

    Goals that have loop iterations (or a progress record) also get an
    ``iterations:`` section: per-iteration status/steps/timestamps
    (grouped per run when retry runs exist), total steps, and the
    latest progress text (capped). Never-run goals have no iterations
    section at all; a goal DB that exists but cannot be read renders
    an explicit ``(unavailable ...)`` marker instead.
    """
    history_limit, error = _positive_int(history_limit, "history_limit",
                                         MAX_HISTORY_LIMIT)
    if error:
        return error
    if history_limit is None:
        history_limit = DEFAULT_HISTORY_LIMIT

    goal, error = _resolve_goal(store, goal_id=goal_id, title=title)
    if error:
        return error

    text = read_goal_text(_resolve_goal_db(goal))
    try:
        history = store.card_history(goal["id"])
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    recent = history[-history_limit:]
    try:
        links = store.links_for_card(goal["id"])
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    try:
        comments = store.comments_for_card(goal["id"])
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    lines = ["goal:", _fmt_goal_record(goal), "", "goal:"]
    lines.append("  title: %s" % text["title"])
    lines.append("  body: %s" % (text["body"] or "(empty)"))
    lines.append("")
    lines.append("links:")
    lines.append(_fmt_link_rows(store, links))
    lines.append("")
    lines.append("blocked_by: %s" % _fmt_blocked_by(store, goal))
    lines.append("")
    lines.append("comments:")
    lines.append(_fmt_comment_rows(comments))
    lines.append("")
    lines.append("history (most recent %d of %d, oldest first):"
                 % (len(recent), len(history)))
    lines.append(_fmt_history_rows(recent))
    # Iterations section is strictly additive and must never fail the
    # tool result (read_iterations_summary degrades internally).
    iterations_section = _fmt_iterations_section(
        read_iterations_summary(_resolve_goal_db(goal)))
    if iterations_section:
        lines.append("")
        lines.append(iterations_section)
    return "\n".join(lines)


def goal_create(store, title: str, description: str = None,
                goal_title: str = None, body: str = None,
                column: str = None,
                workspace: str = None, instance: str = None,
                position=None, feature_id: str = None,
                chat_id: str = None) -> str:
    """Create a goal, then write its goal text.

    ``feature_id`` is required: the goal is a child of that feature
    (the feature must exist; the store raises for an unknown id).

    ``chat_id`` is the id of the chat the goal was created from (the
    dispatch layer supplies it; it is never a model-visible parameter).
    It is forwarded to the store, which stamps it onto the durable
    ``card_created`` event; ``None`` publishes without ``chatId``.
    """
    title = str(title or "").strip()
    if not title:
        return "error: title must not be empty"
    feature_id = str(feature_id).strip() if feature_id else ""
    if not feature_id:
        return "error: feature_id is required; a goal must have a " \
               "feature parent"
    column = str(column).strip() if column else "backlog"
    if column not in COLUMNS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    if position is not None:
        try:
            position = float(position)
        except (TypeError, ValueError):
            return "error: position must be a number"

    try:
        goal = store.create_card(
            title,
            description=description or "",
            column=column,
            position=position,
            workspace=workspace,
            instance=instance,
            feature_id=feature_id,
            chat_id=chat_id,
        )
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    # Write the goal text into the eagerly-created per-goal goal database.
    try:
        write_goal_text(goal["goal_db"],
                        goal_title if goal_title else title,
                        body or "")
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    text = read_goal_text(goal["goal_db"])
    lines = ["created goal:", _fmt_goal_record(goal), "", "goal:"]
    lines.append("  title: %s" % text["title"])
    lines.append("  body: %s" % (text["body"] or "(empty)"))
    return "\n".join(lines)


def goal_update(store, goal_id: str, title: str = None,
                description: str = None, goal_title: str = None,
                body: str = None) -> str:
    """Edit an editable (backlog) goal's fields."""
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"

    try:
        goal = store.get_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    if goal["column"] != EDITABLE_COLUMN:
        return (f"error: goal {goal_id} is in column {goal['column']}; "
                f"only {EDITABLE_COLUMN} goals are editable")

    if title is None and description is None and goal_title is None \
            and body is None:
        return "error: nothing to update (provide title, description, " \
               "or goal_title/body)"

    try:
        if title is not None or description is not None:
            goal = store.update_card(goal_id, title=title,
                                     description=description)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)

    # Rewrite the goal row when any goal field is given, or when the goal
    # title changed (the goal text title follows the goal title by default).
    if goal_title is not None or body is not None or title is not None:
        goal_db = _resolve_goal_db(goal)
        text = read_goal_text(goal_db)
        try:
            write_goal_text(
                goal_db,
                goal_title if goal_title is not None
                else (goal["title"] if title is not None else text["title"]),
                body if body is not None else text["body"],
            )
        except Exception as exc:  # noqa: BLE001 — degrade to a tool result
            return _error(exc)

    text = read_goal_text(_resolve_goal_db(goal))
    lines = ["updated goal:", _fmt_goal_record(goal), "", "goal:"]
    lines.append("  title: %s" % text["title"])
    lines.append("  body: %s" % (text["body"] or "(empty)"))
    return "\n".join(lines)


def goal_delete(store, goal_id: str, scheduler=None) -> str:
    """Delete a goal; its history rows survive.

    A goal whose loop is running is refused: deleting its card would
    remove the goal database out from under the running loop.
    ``scheduler`` is the injected scheduler boundary (duck-typed:
    ``is_running`` / ``current_card_id``); when omitted it is resolved
    from the loaded ``paths`` module. The guard message is shared with
    the board API's delete endpoint through
    ``tools/feature_board/goal_stop_support.py``.
    """
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    try:
        goal = store.get_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    if scheduler is None:
        scheduler = _resolve_scheduler()
    from tools.feature_board.goal_stop_support import check_delete_guards
    error = check_delete_guards(goal, scheduler)
    if error:
        return "error: %s" % error
    try:
        store.delete_card(goal_id)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return (f"deleted goal {goal_id} ({goal['title']!r}); "
            f"goal history rows survive")


def goal_move(store, goal_id: str, column: str, position=None) -> str:
    """Move or reorder a goal; the movement reason is 'user'.

    A goal in ``wip`` cannot be moved manually: the store refuses the
    move (only the scheduler moves cards in/out of wip), so the tool
    returns an error telling the caller to stop the goal first.
    """
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    column = str(column or "").strip()
    if column not in COLUMNS:
        return (f"error: invalid column {column!r} "
                f"(allowed: {', '.join(COLUMNS)})")
    if position is not None:
        try:
            position = float(position)
        except (TypeError, ValueError):
            return "error: position must be a number"
    try:
        goal = store.move_card(goal_id, column, position=position,
                               reason="user")
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    return "moved goal %s (%r) to %s at position %g" % (
        goal["id"], goal["title"], goal["column"], goal["position"])


def _resolve_scheduler():
    """Return the in-server scheduler, or None when none exists.

    The scheduler is a module-level slot on the ``paths`` module that
    the scheduler service writes (bare ``import paths`` — the server
    puts ``ralphman/`` on ``sys.path``). The resolver prefers that
    loaded module object over a package-qualified fork (the twin
    hazard, see ``tools/feature_board/scheduler_slot.py``); a standalone workspace
    gets ``None`` and the guards report "Scheduler is not running."
    """
    from tools.feature_board.scheduler_slot import resolve_scheduler
    return resolve_scheduler()


def goal_stop(store, goal_id: str, scheduler=None) -> str:
    """Stop the running loop for a wip goal (the scheduler keeps running).

    ``scheduler`` is the injected scheduler boundary (duck-typed:
    ``is_running`` / ``current_card_id`` / ``stop_current()``); when
    omitted it is resolved from ``ralphman.paths``. The guard sequence
    is shared with the board API's stop endpoint through
    ``tools/feature_board/goal_stop_support.py`` so both surfaces stay in sync.
    """
    goal_id = str(goal_id or "").strip()
    if not goal_id:
        return "error: goal_id is required"
    if scheduler is None:
        scheduler = _resolve_scheduler()
    try:
        ok, message = stop_goal_loop(store, goal_id, scheduler)
    except Exception as exc:  # noqa: BLE001 — degrade to a tool result
        return _error(exc)
    if not ok:
        return "error: %s" % message
    try:
        goal = store.get_card(goal_id)
        title = goal["title"]
    except Exception as exc:  # noqa: BLE001 — the stop already happened
        return ("Loop stop requested for goal %s (title unavailable: "
                "%s)" % (goal_id, exc))
    return "Loop stop requested for goal %s (%r); the scheduler keeps " \
           "running and will pick the next queued goal." % (goal_id, title)
