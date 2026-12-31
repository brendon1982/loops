#!/usr/bin/env python3
"""Shared harness for the ``test_server_*`` modules split out of the
former ``test_server.py``.

Provides the ``sys.path`` bootstrap, the ``paths`` attribute snapshot
list (``_PATH_ATTRS``) and the ``TEST_POLL_INTERVAL`` constant used by
the HTTP-serving test classes.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "migrations"))

from chat_api import routes as chat_api_routes  # noqa: E402,F401
import goals_api  # noqa: E402,F401
from server_support import index_render  # noqa: E402,F401
import logging_setup  # noqa: E402,F401
import paths  # noqa: E402,F401
import processes  # noqa: E402,F401
import server  # noqa: E402,F401

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.support.test_db import journal_mode_of  # noqa: E402,F401

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``). The per-module tuples used to omit attributes
# ``configure()`` mutates (``BOARD_DB_FILE``, ``board_store``,
# ``coordinator``, ``log_exporter``, the consumers, ``SERVER_LOG``).
from paths_snapshot import PATH_ATTRS as _PATH_ATTRS  # noqa: E402
