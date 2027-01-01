#!/usr/bin/env python3
"""Shared harness for the ``test_server_*`` modules split out of the
former ``test_server.py``.

Provides the ``paths`` attribute snapshot list (``_PATH_ATTRS``) and
the ``TEST_POLL_INTERVAL`` constant used by the HTTP-serving test
classes.
"""

# Shared test bootstrap: the sanctioned path setup.
from ralphman.testing import bootstrap  # noqa: F401
from ralphman.chat_api import routes as chat_api_routes
import ralphman.goals_api
goals_api = ralphman.goals_api  # noqa: F811
from ralphman.server_support import index_render
import ralphman.logging_setup
logging_setup = ralphman.logging_setup  # noqa: F811
import ralphman.paths
paths = ralphman.paths  # noqa: F811
import ralphman.processes
processes = ralphman.processes  # noqa: F811
import ralphman.server
server = ralphman.server  # noqa: F811

from tools.support.test_db import journal_mode_of

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

# Canonical snapshot list: every mutable ``paths`` attribute (see
# ``paths_snapshot.py``). The per-module tuples used to omit attributes
# ``configure()`` mutates (``BOARD_DB_FILE``, ``board_store``,
# ``coordinator``, ``log_exporter``, the consumers, ``SERVER_LOG``).
from ralphman.tests.paths_snapshot import PATH_ATTRS as _PATH_ATTRS
