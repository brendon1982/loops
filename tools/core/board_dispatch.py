"""Board and feature tool dispatch tables and labelling helpers.

The dispatch tables map a tool name to a callable
``(store, arguments) -> result string``; the label helpers produce the
human-readable ``label`` naming the real target of a board/feature tool
call. ``tools/core/dispatch.py`` and ``tools/core/metadata.py`` consume
both.
"""

from __future__ import annotations

from tools.board_insight import board_history
from tools.board_insight import board_stats
from tools.board_insight import goal_events
from tools.feature_board.board_query import MAX_QUERY_LIMIT, board_query
from tools.feature_board.board_search import MAX_SEARCH_LIMIT, board_search
from tools.feature_board.feature_link import feature_link
from tools.feature_board.feature_tools import feature_create
from tools.feature_board.feature_tools import feature_delete
from tools.feature_board.feature_tools import feature_list
from tools.feature_board.feature_tools import feature_read
from tools.feature_board.feature_tools import feature_stop
from tools.feature_board.feature_tools import feature_update
from tools.feature_board.goal_comment import goal_comment
from tools.feature_board.goal_link import goal_link
from tools.feature_board.goal_tag import goal_tag
from tools.feature_board.goal_tools import goal_create
from tools.feature_board.goal_tools import goal_delete
from tools.feature_board.goal_tools import goal_list
from tools.feature_board.goal_tools import goal_move
from tools.feature_board.goal_tools import goal_read
from tools.feature_board.goal_tools import goal_stop
from tools.feature_board.goal_tools import goal_update


def _board_label(name: str, arguments: dict) -> str:
    """Human-readable label for a board tool call.

    The label names the real target of the call: the goal id for
    per-goal tools (``goal_move <goal_id> -> todo``), the title for
    ``goal_create``, the column/filter for listing tools.
    """
    goal_id = str(arguments.get("goal_id", "")).strip()
    column = str(arguments.get("column", "")).strip()
    if name == "goal_create":
        title = str(arguments.get("title", "")).strip()
        return f'{name} "{title}"' if title else name
    if name == "goal_move":
        if goal_id and column:
            return f"{name} {goal_id} -> {column}"
        if goal_id:
            return f"{name} {goal_id}"
        return name
    if goal_id:
        return f"{name} {goal_id}"
    if column:
        return f"{name} {column}"
    return name


def _feature_label(name: str, arguments: dict) -> str:
    """Human-readable label for a feature tool call.

    The label names the real target of the call: the feature id for
    per-feature tools, the title for ``feature_create``, the status
    filter for ``feature_list``.
    """
    feature_id = str(arguments.get("feature_id", "")).strip()
    if name == "feature_create":
        title = str(arguments.get("title", "")).strip()
        return f'{name} "{title}"' if title else name
    if name == "feature_list":
        status = str(arguments.get("status", "")).strip()
        return f"{name} {status}" if status else name
    if feature_id:
        return f"{name} {feature_id}"
    return name


#: Dispatch table for the implemented board tools: name -> a callable
#: ``(store, arguments) -> result string``. Tools not listed here fall
#: through to the "not implemented yet" branch.
_BOARD_CORE_DISPATCH = {
    "goal_list": lambda store, a: goal_list(
        store, column=a.get("column"), search=a.get("search"),
        limit=a.get("limit"), tag=a.get("tag")),
    "goal_read": lambda store, a: goal_read(
        store, goal_id=a.get("goal_id"), title=a.get("title"),
        history_limit=a.get("history_limit")),
    # ``goal_create`` takes an optional ``chat_id`` (the dispatch layer
    # forwards the calling chat's id; every other entry ignores it).
    "goal_create": lambda store, a, chat_id=None: goal_create(
        store, title=a.get("title", ""), description=a.get("description"),
        goal_title=a.get("goal_title"), body=a.get("body"),
        column=a.get("column"),
        workspace=a.get("workspace"), instance=a.get("instance"),
        position=a.get("position"), feature_id=a.get("feature_id"),
        chat_id=chat_id),
    "goal_update": lambda store, a: goal_update(
        store, goal_id=a.get("goal_id", ""), title=a.get("title"),
        description=a.get("description"), goal_title=a.get("goal_title"),
        body=a.get("body")),
    "goal_delete": lambda store, a: goal_delete(
        store, goal_id=a.get("goal_id", "")),
    "goal_move": lambda store, a: goal_move(
        store, goal_id=a.get("goal_id", ""), column=a.get("column", ""),
        position=a.get("position")),
    "goal_stop": lambda store, a: goal_stop(
        store, goal_id=a.get("goal_id", "")),
    "board_history": lambda store, a: board_history(
        store, goal_id=a.get("goal_id"), limit=a.get("limit"),
        offset=a.get("offset")),
    "goal_events": lambda store, a: goal_events(
        store, goal_id=a.get("goal_id", ""),
        iteration=a.get("iteration"), kind=a.get("kind"),
        after=a.get("after"), limit=a.get("limit"),
        tail=a.get("tail")),
    "board_stats": lambda store, a: board_stats(
        store, since_days=a.get("since_days")),
    "board_query": lambda store, a, default_limit=None: board_query(
        store, db=a.get("db", ""), sql=a.get("sql", ""),
        limit=a.get("limit"), default_limit=default_limit),
    "board_search": lambda store, a, default_limit=None: board_search(
        store, query=a.get("query", ""), column=a.get("column"),
        limit=a.get("limit"), default_limit=default_limit),
    "goal_tag": lambda store, a: goal_tag(
        store, goal_id=a.get("goal_id", ""), add=a.get("add"),
        remove=a.get("remove")),
    "goal_link": lambda store, a: goal_link(
        store, goal_id=a.get("goal_id", ""), link_to=a.get("link_to"),
        kind=a.get("kind"), remove=a.get("remove")),
    "goal_comment": lambda store, a: goal_comment(
        store, goal_id=a.get("goal_id", ""), add=a.get("add"),
        author=a.get("author")),
}

#: Dispatch table for the feature tools: name -> a callable
#: ``(store, arguments) -> result string``.
_FEATURE_DISPATCH = {
    # ``feature_create`` takes an optional ``chat_id`` (the dispatch
    # layer forwards the calling chat's id; the other entries ignore
    # it).
    "feature_create": lambda store, a, chat_id=None: feature_create(
        store, title=a.get("title", ""),
        description=a.get("description"), chat_id=chat_id),
    "feature_list": lambda store, a: feature_list(
        store, status=a.get("status"), limit=a.get("limit")),
    "feature_read": lambda store, a: feature_read(
        store, feature_id=a.get("feature_id", ""),
        history_limit=a.get("history_limit")),
    "feature_update": lambda store, a: feature_update(
        store, feature_id=a.get("feature_id", ""), title=a.get("title"),
        description=a.get("description"), status=a.get("status")),
    "feature_delete": lambda store, a: feature_delete(
        store, feature_id=a.get("feature_id", "")),
    "feature_stop": lambda store, a: feature_stop(
        store, feature_id=a.get("feature_id", "")),
    "feature_link": lambda store, a: feature_link(
        store, feature_id=a.get("feature_id", ""),
        link_to=a.get("link_to"), kind=a.get("kind"),
        remove=a.get("remove")),
}


def truncate_board_result(result, max_chars):
    """Hedge-truncate an over-long board/feature tool result.

    Results at or under ``max_chars`` are returned unchanged. Over
    the ceiling, BOTH the head and the tail are kept and the middle
    is omitted behind a marker line (the same style the row-limit
    markers use): a caller tailing a stream (e.g. ``goal_events``,
    ``board_history``) wants the newest content, so keeping only the
    head would be backwards.

    Budget arithmetic: the result renders to
    ``head + marker + tail`` with the total at most ``max_chars``.
    The marker's own length counts against the ceiling, so each half
    gets a budget of ``(max_chars - len(marker)) // 2`` (with
    ``max_chars`` validation at 1000 and the marker under 100 chars,
    both budgets stay positive).

    Whole-line seams: the head budget lands on a newline boundary
    (the head ends just after the last ``\n`` before its budget) and
    the tail budget extends forward to the start of the next line
    (the tail begins just after the first ``\n`` at or after its
    budget), so a line is never cut mid-line and neither half
    exceeds its budget. Edge case: a single-line result has no
    newline seam at all, so both sides fall back to a raw char cut
    at the budget.
    """
    if max_chars is None or result is None:
        return result
    if len(result) <= max_chars:
        return result
    # Build the marker with an upper-bound omitted count first, to
    # learn its rendered length (the marker's own chars count against
    # the ceiling). The digit count can only shrink once the real
    # count is known, so the budgets stay stable.
    marker_template = ("\n... truncated: %d chars omitted "
                       "(boardToolMaxChars=%d) ...\n")
    marker = marker_template % (len(result), max_chars)
    budget = max((max_chars - len(marker)) // 2, 1)

    head_cut = min(budget, len(result))
    seam = result.rfind("\n", 0, head_cut)
    if seam != -1:
        head_cut = seam + 1  # end AFTER the newline: last whole line
    head = result[:head_cut]

    tail_start = max(len(result) - budget, 0)
    seam = result.find("\n", tail_start)
    if seam != -1:
        tail_start = seam + 1  # begin AFTER the newline: first whole line
    tail = result[tail_start:]

    omitted = len(result) - len(head) - len(tail)
    marker = marker_template % (omitted, max_chars)
    return head + marker + tail


def _board_dispatch_with_limits(name: str, query_limit, search_limit):
    """Return the dispatch callable for ``name`` with injected row limits.

    ``board_query`` / ``board_search`` accept a ``default_limit``
    keyword (the row/card cap used when the caller omits ``limit``);
    the injected ``query_limit`` / ``search_limit`` are forwarded as
    ``default_limit``. ``None`` keeps the module default, so the plain
    dispatch table entry is returned unchanged for every other tool.
    """
    dispatch = _BOARD_CORE_DISPATCH[name]
    if name == "board_query" and query_limit is not None:
        return lambda store, a: dispatch(
            store, a, default_limit=min(query_limit, MAX_QUERY_LIMIT))
    if name == "board_search" and search_limit is not None:
        return lambda store, a: dispatch(
            store, a, default_limit=min(search_limit, MAX_SEARCH_LIMIT))
    return dispatch
