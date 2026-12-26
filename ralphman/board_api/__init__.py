"""Board API helpers, split into route-group modules.

Extracted from ``server.py``: card CRUD wrappers,
movement, history, the card-event poller, and the goal-DB text/event
readers. Path/store access goes through ``paths``; board events are
published on the shared event bus.

The former single ``board_api.py`` module (1,344 lines) is now a
package with one module per route group, mirroring the ``board``
package's mixin layout:

* :mod:`~ralphman.board_api._common` — id validation, SSE channel
  names, the durable-publish helpers, the query-string parser;
* :mod:`~ralphman.board_api.goal_db` — the goal-DB text/event readers;
* :mod:`~ralphman.board_api.cards` — card CRUD/movement/stop, the
  paged event/iteration readers, and the card-event poller;
* :mod:`~ralphman.board_api.tags` — card tags, links, and comments;
* :mod:`~ralphman.board_api.features` — feature CRUD/move/stop/history
  and the board-wide history paging endpoint;
* :mod:`~ralphman.board_api.routes` — the ``handle_*`` HTTP route
  bodies the router in ``server.py`` delegates to.

Every public name the monolith exposed is re-exported here, so
``import board_api`` (and ``from ralphman import board_api``) keeps
working unchanged.
"""

from __future__ import annotations

from ._common import (  # noqa: F401  (re-exported public names)
    BOARD_CHANNEL,
    CARD_CHANNEL_PREFIX,
    FEATURE_CHANNEL_PREFIX,
    _card_channel,
    _feature_channel,
    _publish_board,
    _publish_feature_transition,
    _publish_goal_transition,
    _query_params,
    validate_card_id,
    validate_feature_id,
)
from ._common import board_module  # noqa: F401  (re-exported for sse.py)
from ._common import sqlite_conn  # noqa: F401  (re-exported)
from .cards import (  # noqa: F401  (re-exported public names)
    CARD_POLL_INTERVAL,
    _card_poll_lock,
    _card_poll_loop,
    _card_poll_stop,
    _card_poll_thread,
    _card_watch,
    _ensure_card_poller,
    _stop_card_poller,
    _subscribe_card_channel,
    _unsubscribe_card_channel,
    board_snapshot,
    card_events,
    card_history,
    card_iterations,
    create_board_card,
    delete_board_card,
    force_progress_board_card,
    get_board_card,
    move_board_card,
    stop_board_card,
    update_board_card,
)
from .features import (  # noqa: F401  (re-exported public names)
    _feature_cards_payload,
    _feature_in_flight,
    _set_feature_position,
    board_history,
    create_feature,
    delete_feature,
    feature_history,
    get_feature,
    list_features,
    move_feature,
    remove_feature_worktree,
    stop_feature,
    update_feature,
)
from .features_archive import (  # noqa: F401  (re-exported public names)
    ARCHIVED_PAGE_DEFAULT,
    ARCHIVED_PAGE_MAX,
    archive_feature,
    list_archived_features,
    unarchive_feature,
)
from .goal_db import (  # noqa: F401  (re-exported helpers)
    _connect_goal_db,
    _read_goal_events,
    _read_goal_iterations,
    _read_goal_progress,
    _read_goal_text,
    _write_goal_text,
)
from .routes import (  # noqa: F401  (re-exported public names)
    handle_board_delete,
    handle_board_get,
    handle_board_post,
    handle_board_put,
    handle_feature_delete,
    handle_feature_get,
    handle_feature_put,
)
from .routes_archive import (  # noqa: F401  (re-exported public names)
    handle_archived_get,
    handle_feature_archive_post,
)
from .tags import (  # noqa: F401  (re-exported public names)
    add_card_comment,
    card_comments,
    card_links,
    card_tags,
    update_card_tags,
)

__all__ = [
    "ARCHIVED_PAGE_DEFAULT",
    "ARCHIVED_PAGE_MAX",
    "BOARD_CHANNEL",
    "CARD_CHANNEL_PREFIX",
    "CARD_POLL_INTERVAL",
    "FEATURE_CHANNEL_PREFIX",
    "add_card_comment",
    "archive_feature",
    "board_history",
    "board_module",
    "board_snapshot",
    "card_comments",
    "card_events",
    "card_history",
    "card_iterations",
    "card_links",
    "card_tags",
    "create_board_card",
    "create_feature",
    "delete_board_card",
    "delete_feature",
    "force_progress_board_card",
    "feature_history",
    "get_board_card",
    "get_feature",
    "handle_archived_get",
    "handle_board_delete",
    "handle_board_get",
    "handle_board_post",
    "handle_board_put",
    "handle_feature_archive_post",
    "handle_feature_delete",
    "handle_feature_get",
    "handle_feature_put",
    "list_archived_features",
    "list_features",
    "move_board_card",
    "move_feature",
    "stop_board_card",
    "stop_feature",
    "unarchive_feature",
    "update_board_card",
    "update_card_tags",
    "update_feature",
    "validate_card_id",
    "validate_feature_id",
]
