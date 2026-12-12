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

import goals_api  # noqa: E402,F401
import index_render  # noqa: E402,F401
import logging_setup  # noqa: E402,F401
import paths  # noqa: E402,F401
import processes  # noqa: E402,F401
import server  # noqa: E402,F401

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", ".."))
from tools.test_db import journal_mode_of  # noqa: E402,F401

#: ``serve_forever`` poll interval for the test HTTP servers. Kept small so
#: ``shutdown()`` returns promptly; see ``test_board_api.py`` for details.
TEST_POLL_INTERVAL = 0.01

_PATH_ATTRS = ("ROOT_DIR", "GOALS_DIR", "RUNS_DIR", "FEEDER_SCRIPT",
               "FEEDER_LOG", "FEEDER_PID_FILE", "LOOP_PID_FILE",
               "INSTANCE",
               "DATA_DIR", "CHAT_DB_FILE", "chat_store",
               "settings_store")
